import gettext
import re
from contextlib import AbstractContextManager, contextmanager
from gettext import GNUTranslations, NullTranslations
from pathlib import Path
from typing import (
    Any,
    Dict,
    Generator,
    List,
    Optional,
    Protocol,
    Union,
    cast,
)

import click
import requests
from docx import Document
from docx.document import Document as DocumentObject
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.oxml.text.paragraph import CT_P
from docx.oxml.xmlchemy import BaseOxmlElement
from docx.shared import Cm, Length, RGBColor
from docx.table import Table, _Cell
from docx.text.paragraph import Paragraph
from lxml import etree
from lxml.etree import Element
from markdown import markdown as md
from requests.exceptions import InvalidSchema, MissingSchema
from ruamel.yaml import YAML


class TextRow(Protocol):
    def __call__(self, first: str, *rest: str) -> None: ...


class MarkdownRow(Protocol):
    def __call__(self, first: str, *rest: str | None) -> None: ...


class NestedTable(Protocol):
    def __call__(
        self,
        inner_widths: list[Cm],
        **inner_format_args: Any,
    ) -> AbstractContextManager[Table]: ...


# mark translations; actual translation later when we know language
_ = lambda x: x  # noqa: E731

OBLIGATION = {  # convert required to Obligation
    'mandatory': _('Mandatory'),
    'conditional': _('Conditional'),
    'optional': _('Optional'),
}

OCCURENCE = [
    _('Single'),
    _('Repeatable'),
]

VALIDATION = [
    _('This field must not be empty'),
]

FORMAT_TYPE = {  # convert datastore_type to Format Type
    'bigint': _('Integer'),
    'int': _('Integer'),
    'year': _('Integer'),
    'month': _('Integer'),
    'numeric': _('Numeric'),
    'money': _('Numeric'),
    'text': _('Text'),
    '_text': _('Controlled List'),
    'text array': _('Controlled List'),
    'date': _('Date'),
    'timestamp': _('Timestamp'),
}

STRINGS = [
    _(
        'Describes the condition or conditions according to which a value shall be '
        'present in English. Indicates what the system will accept in this field.'
    ),
    _(
        'Describes the condition or conditions according to which a value shall be '
        'present in French. Indicates what the system will accept in this field.'
    ),
]

NAP_MATCH = re.compile(r'^nap(\d)*$')

EXCEL_STYLE_LABELS = {
    'excel_header_style': (_('Sheet Headings'), _('e.g. Resource Name')),
    'excel_column_heading_style': (_('Column Headings'), _('e.g. Field Label')),
    'excel_example_style': (_('Example Rows'), _('e.g. Example Value')),
    'excel_edge_style': (_('Required Cells'), ''),
    'excel_error_style': (_('Errored Cells'), _('e.g. Data Cell Input Error')),
}

DEFAULT_EXCEL_STYLES = {
    'excel_header_style': {  # Sheet Headings
        'PatternFill': {'patternType': 'solid', 'fgColor': 'FF90AFC5'},
        'Font': {'color': 'FF000000', 'bold': True, 'size': 16},
    },
    'excel_column_heading_style': {  # Column Headings
        'PatternFill': {'patternType': 'solid', 'fgColor': 'FF90AFC5'},
        'Font': {'color': 'FF000000', 'underline': 'single'},
    },
    'excel_example_style': {  # Example Rows
        'PatternFill': {'patternType': 'solid', 'fgColor': 'FFDDD9C4'},
        'Font': {'color': 'FF000000'},
    },
    'excel_edge_style': {  # Required Cells
        'PatternFill': {'patternType': 'solid', 'fgColor': 'FF336B87'},
        'Font': {'color': 'FFFFFFFF'},
    },
    'excel_error_style': {  # Errored Cells
        'PatternFill': {'patternType': 'solid', 'fgColor': 'FFC00000'},
        'Font': {'color': 'FFFFFFFF'},
    },
}


@click.command()
@click.argument('lang', type=click.Choice(['en', 'fr']))
@click.argument('pd_type', type=click.STRING)
@click.argument('filename', type=click.Path())
@click.option(
    '-g',
    '--github',
    type=click.STRING,
    help='Github branch of open-data/ckanext-canada to use'
    ' as the remote YAML Schema for more advanced DEPs.',
)
@click.option(
    '-d',
    '--domain',
    type=click.STRING,
    help='Remote URL to use for JSON Recombinant Schemas. Default: '
    'https://open.canada.ca/data',
)
def deplane(
    lang: str,
    pd_type: str,
    filename: str,
    github: Optional[str] = None,
    domain: Optional[str] = 'https://open.canada.ca/data',
):
    """
    Create Data Element Profile docx based on ckanext-recombinant json schema
    """
    if not github:
        github = 'master'
    if not domain:
        domain = 'https://open.canada.ca/data'
    if not filename.lower().endswith('.docx'):
        click.echo('Output filename must be a Word Doc file [.docx]. Exiting...')
        return
    click.echo('Using translation file for language: %s' % lang)
    french_trans = gettext.translation(
        'deplane',
        Path(__file__).parent.parent / 'i18n',
        languages=['fr'],
    )
    french_trans.install()
    _yaml = YAML()
    if lang == 'en':
        trans = gettext.NullTranslations()
    else:
        trans = french_trans
    if github:
        r = f'https://raw.githubusercontent.com/open-data/ckanext-canada/refs/heads/{github}/ckanext/canada/tables/{pd_type}.yaml'
        click.echo('Fetching geno for %s from Github remote: %s' % (pd_type, r))
        f = requests.get(r).content
        geno = _yaml.load(f)
        write_docx(
            geno,
            filename,
            trans,
            lang,
            french_trans,
            remote_choices=f'https://raw.githubusercontent.com/open-data/ckanext-canada/refs/heads/{github}/ckanext/canada/tables',
            developer_fields=True,
        )
        click.echo('DONE!')
        return
    url = f'{domain}/recombinant/schema/{pd_type}.json'
    try:
        geno = requests.get(url).json()
        click.echo('Fetching geno from remote JSON: %s' % url)
    except InvalidSchema, MissingSchema:
        url = pd_type
        with open(url) as f:
            geno = _yaml.load(f)
        click.echo('Fetching geno from file: %s' % url)
    if not geno:
        click.echo('Failed to load geno from: %s' % url)
        return
    write_docx(geno, filename, trans, lang, french_trans)
    click.echo('DONE!')


def write_docx(  # noqa: C901
    schema: Dict[str, Any],
    filename: str,
    trans: Union[GNUTranslations, NullTranslations],
    lang: str,
    french_trans: Union[GNUTranslations, NullTranslations],
    remote_choices: Optional[str] = None,
    developer_fields: Optional[bool] = False,
):
    """
    :param schema: recombinant-schema json dict
    :param filename: output docx filename to create
    :param trans: gettext translation object for language selected
    :param lang: language code selected (en/fr)
    """
    _ = trans.gettext
    _yaml = YAML()

    document = Document(str(Path(__file__).parent / 'template.docx'))
    section = document.sections[0]

    title = schema['title']
    if isinstance(title, dict):
        title = title[lang]

    section.different_first_page_header_footer = True
    section.first_page_header.paragraphs[0].text = ''
    section.header.paragraphs[0].text = _('Data Element Profile') + ' : ' + title

    # replace existing "TITLE" / "Subtitle" text
    document.paragraphs[0].runs[0].font.size = Cm(1.2)  # template title too large
    document.paragraphs[0].runs[0].text = _('Data Element Profile')
    document.paragraphs[0].runs[2].text = title
    # clear out the rest of the example text
    for para in reversed(document.paragraphs[2:]):
        delete_paragraph(para)

    if schema.get('front_matter'):
        insert_markdown(document, schema['front_matter'][lang])

    document.add_heading(_('Legend'), 1)
    document.add_paragraph(
        _(
            'The following sample table provides a description of '
            'each field you will see for all elements:'
        )
    )

    with build_table(
        document, [Cm(4.69), Cm(11.80)], top_color='d9d9d9', left_color='c6d9f1'
    ) as (trow, mrow, ttable):
        trow(_('Attribute'), _('Attribute Description'))
        trow(
            _('Field Name EN'),
            _(
                'This text should correspond directly with the '
                'field name in your template in English'
            ),
        )
        trow(
            _('Field Name FR'),
            _(
                'This text should correspond directly with the '
                'field name in your template in French'
            ),
        )
        trow(
            _('Description EN'),
            _('This provides a brief description of the element in English'),
        )
        trow(
            _('Description FR'),
            _('This provides a brief description of the element in French'),
        )
        mrow(
            _('Obligation'),
            _("""
Indicates whether the element is required to always or sometimes be present
(i.e., contain a value). Options are:

- Mandatory
- Conditional
- Optional"""),
        )
        mrow(
            _('Occurrence'),
            _("""
Indicates whether the element can have multiple values or not. Options are:

- Single
- Repeatable"""),
        )
        mrow(
            _('Format Type'),
            _("""
Options are:

- Integer (e.g. page count, year or month number)
- Numeric (e.g. decimal, currency values)
- Text
- Controlled List (e.g. one or more codes from a controlled list)
- Date (YYYY-MM-DD)
- Timestamp (YYYY-MM-DD hh:mm:ss)"""),
        )
        trow(
            _('Validation EN'),
            _(
                """Describes the condition or conditions according
to which a value shall be present in English.
Indicates what the system will accept in this field."""
            ),
        )
        trow(
            _('Validation FR'),
            _(
                """Describes the condition or conditions according
to which a value shall be present in French.
Indicates what the system will accept in this field."""
            ),
        )
        trow(
            _('Example Value'),
            _(
                'Provide one or more real examples of the values that may appear, '
                'e.g. “CODE1” or “Family Services Reform Program”'
            ),
        )

    document.add_paragraph(_('\nControlled List Values:'))
    with build_table(document, [Cm(3.69), Cm(6.4), Cm(6.4)], top_color='d9d9d9') as (
        trow,
        mrow,
        ttable,
    ):
        trow(_('Code'), _('English'), _('French'))
        trow('CODE1', _('English Description 1'), _('French Description 1'))
        trow('CODE2', _('English Description 2'), _('French Description 2'))

    document.add_heading(_('\nTemplate Styles'), 1)
    document.add_paragraph(
        _(
            'The following table provides the current, configurable styling '
            'for the Excel Templates:'
        )
    )
    with build_table(
        document, [Cm(4.69), Cm(11.80)], top_color='d9d9d9', left_color='c6d9f1'
    ) as (trow, mrow, ttable):
        trow(_('Classification'), _('Current Styling'))
        for style, style_obj in DEFAULT_EXCEL_STYLES.items():
            _style_obj = dict(style_obj, **schema.get(style, {}))
            fill_color = str(_style_obj['PatternFill']['fgColor']).strip()[-6:]
            font_color = str(_style_obj['Font']['color']).strip()[-6:]
            trow(
                EXCEL_STYLE_LABELS[style][0],
                EXCEL_STYLE_LABELS[style][1],
                bg_color=fill_color,  # pyright: ignore[reportCallIssue]
                font_color=font_color,  # pyright: ignore[reportCallIssue]
            )

    document.add_page_break()

    for rnum, res in enumerate(schema['resources'], 1):
        res_title = res['title']
        if isinstance(res_title, dict):
            res_title = res_title[lang]

        document.add_heading(res_title + '\n', 1)

        rname = res.get('resource_name', '')
        is_national_action_plan = NAP_MATCH.match(rname) is not None
        nap_version = None
        if is_national_action_plan:
            nap_version = int(rname.replace('nap', ''))

        for fnum, field in enumerate(res['fields'], 1):
            typ = field.get('type', field.get('datastore_type'))
            fid = field.get('id', field.get('datastore_id'))
            is_developer_field = False
            developer_tags = []
            is_pub_field = field.get('published_resource_computed_field', False)
            is_data_comp_field = field.get('data_input_computed_field', False)
            if is_pub_field:
                is_developer_field = True
                developer_tags.append('published_computed_field')
            if is_data_comp_field:
                is_developer_field = True
                developer_tags.append('data_computed_field')
            if not field.get('import_template_include', True):
                is_developer_field = True
                developer_tags.append('no_template')
                if not developer_fields:
                    continue
            if not field.get('visible_to_public', True):
                is_developer_field = True
                developer_tags.append('no_visible')
                if not developer_fields:
                    continue
            if fid == 'owner_org' or fid == 'owner_org_title':
                is_developer_field = True
                developer_tags.append('org_meta')
                if not developer_fields:
                    continue

            flabel = (
                field['label']
                if isinstance(field['label'], str)
                else field['label'][lang]
            )
            document.add_heading(f'{rnum}-{fnum} {flabel}\n', 2)

            top_color = 'd9d9d9'
            left_color = 'c6d9f1'
            right_color = None
            if is_developer_field:
                with build_table(
                    document,
                    [Cm(4.69), Cm(11.80)],
                    top_color='b3b3b3',
                ) as (trow, mrow, ttable):
                    trow(_('Developer Use Only'), ','.join(developer_tags))
                top_color = 'cacaca'
                left_color = 'cacaca'
                right_color = 'cacaca'

            with build_table(
                document,
                [Cm(4.69), Cm(11.80)],
                top_color=top_color,
                left_color=left_color,
                right_color=right_color,
            ) as (trow, mrow, ttable):
                trow(_('Attribute'), _('Attribute Description'))

                flabel_en = (
                    field['label']
                    if isinstance(field['label'], str)
                    else field['label']['en']
                )
                flabel_fr = (
                    field['label']
                    if isinstance(field['label'], str)
                    else field['label']['fr']
                )
                if flabel_fr == flabel_en:
                    flabel_fr = ''
                trow(_('Field Name EN'), flabel_en)
                trow(_('Field Name FR'), flabel_fr)

                trow(_('ID'), fid)

                mrow(_('Description EN'), field.get('description', {}).get('en', ''))
                mrow(_('Description FR'), field.get('description', {}).get('fr', ''))

                # JSON Schema vs YAML Schema obligations gets a bit complicated...
                obligation_en = field.get('obligation', 'optional')
                if not isinstance(obligation_en, dict) and obligation_en in OBLIGATION:
                    obligation_en = trans.gettext(OBLIGATION[obligation_en])
                elif isinstance(obligation_en, dict):
                    obligation_en = obligation_en.get('en')
                    if obligation_en in OBLIGATION:
                        obligation_en = trans.gettext(OBLIGATION[obligation_en])
                    else:
                        obligation_en = trans.gettext(str(obligation_en))
                if not obligation_en:
                    obligation_en = trans.gettext('Optional')
                obligation_fr = field.get('obligation', 'optional')
                if not isinstance(obligation_fr, dict) and obligation_fr in OBLIGATION:
                    obligation_fr = french_trans.gettext(OBLIGATION[obligation_fr])
                elif isinstance(obligation_fr, dict):
                    obligation_fr = obligation_fr.get('fr')
                    if obligation_fr in OBLIGATION:
                        obligation_fr = french_trans.gettext(OBLIGATION[obligation_fr])
                    else:
                        obligation_fr = french_trans.gettext(str(obligation_fr))
                elif (
                    isinstance(obligation_fr, str)
                    and obligation_fr in OBLIGATION.values()
                ):
                    obligation_fr = french_trans.gettext(obligation_fr)
                if not obligation_fr:
                    obligation_fr = french_trans.gettext('Optional')

                mrow(_('Obligation EN'), obligation_en)
                mrow(_('Obligation FR'), obligation_fr)

                trow(_('Occurrence'), trans.gettext(field.get('occurrence', 'Single')))

                mrow(_('Format Type'), trans.gettext(FORMAT_TYPE[typ]))

                # There are some basic string validations instead of en/fr dicts
                validation_en = field.get('validation', '')
                if isinstance(validation_en, dict):
                    validation_en = validation_en.get('en', '')
                elif isinstance(validation_en, str) and validation_en in VALIDATION:
                    validation_en = trans.gettext(validation_en)
                elif isinstance(validation_en, str):
                    validation_en = validation_en
                validation_fr = field.get('validation', '')
                if isinstance(validation_fr, dict):
                    validation_fr = validation_fr.get('fr', '')
                elif isinstance(validation_fr, str) and validation_fr in VALIDATION:
                    validation_fr = french_trans.gettext(validation_fr)
                elif isinstance(validation_fr, str):
                    validation_fr = validation_fr
                trow(_('Validation EN'), validation_en)
                trow(_('Validation FR'), validation_fr)

                if field.get('character_limit', field.get('max_chars')):
                    trow(
                        _('Character Limit'),
                        str(field.get('character_limit', field.get('max_chars'))),
                    )

                eg_r = res.get(
                    'example_record', res.get('examples', {}).get('record', None)
                )
                if (
                    not is_pub_field
                    and not is_data_comp_field
                    and not is_developer_field
                    and eg_r.get(fid)
                ):
                    eg = eg_r[fid]
                    if isinstance(eg, list):
                        eg = ','.join(eg)
                    trow(_('Example Value'), str(eg))

                if 'choices_file' in field:
                    cf = (
                        (' (' + remote_choices + '/' + field['choices_file'] + ')')
                        if remote_choices
                        else ''
                    )
                    trow(_('Choices File'), str(field['choices_file']) + cf)

                if 'choices_fiscal_year' in field:
                    fdict = field['choices_fiscal_year']
                    trow(
                        _('Dynamic Choices (func)'),
                        f'choices_fiscal_year(min_year:{fdict.get("min_year", 2005)},'
                        f'max_year:{fdict.get("max_year", 2005)},'
                        f'month_start:{fdict.get("month_start", 4)})',
                    )

                if 'choices_reference_table' in field:
                    ftable = f'https://open.canada.ca/data/api/action/datastore_search?resource_id={field["choices_reference_table"]}'
                    fquery = (
                        (' (' + field['choices_filter_query'] + ')')
                        if 'choices_filter_query' in field
                        else ''
                    )
                    trow(
                        _('Dynamic Choices (table)'),
                        f'{field["choices_reference_table"]} ({ftable}){fquery}',
                    )

            fchoices = field.get('choices')
            if 'choices_file' in field and remote_choices:
                cf = remote_choices + '/' + field['choices_file']
                rf = requests.get(cf)
                if cf.endswith('.json'):
                    fchoices = rf.json()
                elif cf.endswith('.yaml') or cf.endswith('.yml'):
                    fchoices = _yaml.load(rf.content)
                click.echo('Fetching choices for %s from Github remote: %s' % (fid, cf))
            if fchoices:
                document.add_paragraph(_('\nControlled List Values:'))
                with build_table(
                    document, [Cm(3.69), Cm(6.4), Cm(6.4)], top_color='d9d9d9'
                ) as (trow, mrow, ttable):
                    trow(_('Code'), _('English'), _('French'))
                    for c, v in fchoices.items():
                        if isinstance(v, dict):
                            trow(c, v.get('en', ''), v.get('fr', ''))
                        else:
                            trow(c, v, v)
                        # Special stuff for National Action Plans
                        if (
                            is_national_action_plan
                            and isinstance(v, dict)
                            and (
                                'due_date' in v
                                or 'deadline' in v
                                or 'lead_dept' in v
                                or 's4d' in v
                            )
                        ):
                            with ttable(
                                [Cm(3.69), Cm(12.8)],
                                top_color='ddd8e8',
                                left_color='e3e3e3',
                            ) as innerT:
                                cells = innerT.add_row().cells
                                cells[0].text = _('Extras for: %s') % c
                                cells[1].text = _('Extra Value')

                                if nap_version == 5:
                                    cells = innerT.add_row().cells
                                    cells[0].text = _('Due Date')
                                    default = 'TODO - supply value (must be one '
                                    'of reporting_period values)'
                                    cells[1].text = v.get('due_date') or default

                                cells = innerT.add_row().cells
                                cells[0].text = _('Deadline (English)')
                                default = 'TODO - supply value (semantics e.g. '
                                '"First of June 2026")'
                                cells[1].text = (
                                    v.get('deadline', {}).get('en') or default
                                )

                                cells = innerT.add_row().cells
                                cells[0].text = _('Deadline (French)')
                                default = 'TODO - supply value (semantics e.g. '
                                '"First of June 2026")'
                                cells[1].text = (
                                    v.get('deadline', {}).get('fr') or default
                                )

                                cells = innerT.add_row().cells
                                cells[0].text = _('Lead Department')
                                default = 'TODO - supply value (must be organization '
                                'abbreviation found here: https://open.canada.ca/data/en/api/action/organization_list)'
                                lead = v.get('lead_dept')
                                if not lead:
                                    lead = default
                                elif isinstance(lead, list):
                                    lead = ','.join(lead)
                                cells[1].text = lead

                                if nap_version == 5:
                                    cells = innerT.add_row().cells
                                    cells[0].text = _('Summit for Democracy')
                                    default = 'TODO - supply value (must be '
                                    '"true" or "false")'
                                    cells[1].text = str(v.get('s4d')) or default
                        # :END: Special stuff for National Action Plans :END:

            document.add_paragraph('\n\n')

        document.add_page_break()

    document.save(filename)


def delete_paragraph(para: Paragraph) -> None:
    p: CT_P = para._element
    parent = p.getparent()
    if parent is None:
        return
    parent.remove(p)
    # p._p = p._element = None


@contextmanager
def build_table(  # noqa: C901
    document: DocumentObject, widths: List[Cm], **format_args: Any
) -> Generator[tuple[TextRow, MarkdownRow, NestedTable], None, None]:
    """
    Context manager for building a table with text rows and markdown rows

    Yields (trow, mrow) functions for adding text/markdown rows to the table
    """
    table = document.add_table(rows=0, cols=len(widths))
    table.autofit = False

    def trow(
        first: str,
        *rest: Any,
        bg_color: Optional[str] = None,
        font_color: Optional[str] = None,
    ):
        """Add a text row to table"""
        cells = table.add_row().cells
        cells[0].text = first
        for i, c in enumerate(rest, 1):
            cells[i].text = c
            if bg_color:
                set_cell_background(cells[i], bg_color)
            if font_color:
                set_cell_font_color(cells[i], font_color)

    def mrow(
        first: str,
        *rest: Any,
        bg_color: Optional[str] = None,
        font_color: Optional[str] = None,
    ):
        """Add a markdown row to table"""
        cells = table.add_row().cells
        cells[0].text = first
        for i, c in enumerate(rest, 1):
            if c:
                delete_paragraph(cells[i].paragraphs[0])
            insert_markdown(cells[i], c)
            if bg_color:
                set_cell_background(cells[i], bg_color)
            if font_color:
                set_cell_font_color(cells[i], font_color)

    @contextmanager
    def ttable(inner_widths: List[Cm], **inner_format_args: Any):
        """Add a nested table"""
        cells = table.add_row().cells
        cell_1 = cells[0]
        cell_n = cells[-1]
        merged_cell = cell_1.merge(cell_n)
        merged_cell._element.clear_content()  # clear leading paragraph
        innerTable = merged_cell.add_table(rows=0, cols=len(inner_widths))
        set_cell_margins(merged_cell, top=Cm(0), bottom=Cm(0), start=Cm(0), end=Cm(0))
        yield innerTable
        format_table(innerTable, widths=inner_widths, **inner_format_args)

    yield trow, mrow, ttable

    format_table(table, widths=widths, **format_args)


def set_cell_margins(cell: _Cell, **kwargs: Length):
    """
    Set the margins for a table cell.

    Values are specified in twentieths of a point (1/1440 of a centimeter).
    Use the docx.shared.Cm for convenience.

    Usage:
    set_cell_margins(cell, top=Cm(0), bottom=Cm(0), start=Cm(0), end=Cm(0))
    """
    tc = cell._tc
    tcPr = cast(BaseOxmlElement, tc.get_or_add_tcPr())
    tcMar = cast(BaseOxmlElement, OxmlElement('w:tcMar'))
    for m in ('top', 'start', 'bottom', 'end'):
        if m in kwargs:
            node = cast(BaseOxmlElement, OxmlElement(f'w:{m}'))
            # Ensure the value is an integer representing twentieths of a point
            value_dxa = int(kwargs[m].emu / 6350)
            node.set(qn('w:w'), str(value_dxa))
            node.set(qn('w:type'), 'dxa')
            tcMar.append(node)
    tcPr.append(tcMar)


def insert_markdown(document: Union[DocumentObject, _Cell], markdown: str):  # noqa: C901
    """
    Insert markdown into docx document, best effort conversion
    """
    if not markdown:
        return
    html = md(
        markdown,
        extensions=['tables'],
    )
    root = etree.HTML(html)
    try:
        root[0]
    except IndexError, TypeError:
        return

    for element in root[0]:
        if isinstance(document, DocumentObject):
            if element.tag == 'h1':
                document.add_heading(str(element.text), 1)
            elif element.tag == 'h2':
                document.add_heading(str(element.text), 2)
            elif element.tag == 'h3':
                document.add_heading(str(element.text), 3)

        elif element.tag == 'p':
            p = document.add_paragraph(str(element.text).strip())
            finish_paragraph(p, element)

        elif element.tag == 'ul':
            for li in element:
                p = document.add_paragraph(str(li.text), style='List Bullet')
                finish_paragraph(p, li)

        elif element.tag == 'ol':
            for li in element:
                p = document.add_paragraph(str(li.text), style='List Number')
                finish_paragraph(p, li)

        elif element.tag == 'table':
            thead = element[0]
            table = document.add_table(rows=0, cols=len(thead[0]))
            for td, cell in zip(thead[0], table.add_row().cells):
                cell.text = str(td.text)

            tbody = element[1]
            for tr in tbody:
                for td, cell in zip(tr, table.add_row().cells):
                    cell.text = str(td.text)

            format_table(table, top_color='d9d9d9')

        else:
            assert 0, element.tag


def set_cell_background(cell: _Cell, color: Optional[str] = None):
    """
    Set a cell's background color
    """
    tc_pr = cast(BaseOxmlElement, cell._tc.get_or_add_tcPr())
    shading = tc_pr.find(qn('w:shd'))
    if color is None:
        if shading is not None:
            tc_pr.remove(shading)
        return
    if shading is None:
        shading = cast(BaseOxmlElement, OxmlElement('w:shd'))
        tc_pr.append(shading)
    shading.set(qn('w:fill'), color[-6:].upper())


def set_cell_font_color(cell: _Cell, color: Optional[str] = None):
    """
    Set font color for all runs in a cell
    """
    if color is None:
        return
    rgb = RGBColor.from_string(color[-6:].upper())
    for paragraph in cell.paragraphs:
        for run in paragraph.runs:
            run.font.color.rgb = rgb


def format_table(  # noqa: C901
    table: Table,
    widths: Optional[List[Cm]] = None,
    top_color: Optional[str] = None,
    left_color: Optional[str] = None,
    right_color: Optional[str] = None,
):
    if widths:
        # for Word
        for row in table.rows:
            for i, w in enumerate(widths):
                row.cells[i].width = w
        # for Libreoffice
        for i, w in enumerate(widths):
            table.columns[i].width = w

    if left_color:
        for cell in table.columns[0].cells:
            element = parse_xml(
                r'<w:shd {} w:fill="{}"/>'.format(nsdecls('w'), left_color)
            )
            cast(BaseOxmlElement, cell._tc.get_or_add_tcPr()).append(element)

    if right_color and len(table.columns) > 1:
        for cell in table.columns[1].cells:
            element = parse_xml(
                r'<w:shd {} w:fill="{}"/>'.format(nsdecls('w'), right_color)
            )
            cast(BaseOxmlElement, cell._tc.get_or_add_tcPr()).append(element)

    if top_color:
        for cell in table.rows[0].cells:
            element = parse_xml(
                r'<w:shd {} w:fill="{}"/>'.format(nsdecls('w'), top_color)
            )
            cast(BaseOxmlElement, cell._tc.get_or_add_tcPr()).append(element)


def finish_paragraph(p: Paragraph, element: Element):
    """
    add children of element as runs at the end of p, best effort
    """
    for sub in element:
        if sub.tag == 'em':
            p.add_run(sub.text).italic = True
        elif sub.tag == 'b':
            p.add_run(sub.text).bold = True
        elif sub.tag == 'a':
            add_hyperlink(p, sub.attrib['href'], str(sub.text))
        else:
            p.add_run(sub.text)
        if sub.tail:
            p.add_run(sub.tail)


def add_hyperlink(paragraph: Paragraph, url: str, text: str) -> BaseOxmlElement:
    """
    A function that places a hyperlink within a paragraph object.
    from https://github.com/python-openxml/python-docx/issues/74

    :param paragraph: The paragraph we are adding the hyperlink to.
    :param url: A string containing the required url
    :param text: The text displayed for the url
    :return: The hyperlink object
    """

    # This gets access to the document.xml.rels file and gets a new relation id value
    part = paragraph.part
    r_id = part.relate_to(url, RELATIONSHIP_TYPE.HYPERLINK, is_external=True)

    # Create the w:hyperlink tag and add needed values
    hyperlink = cast(BaseOxmlElement, OxmlElement('w:hyperlink'))
    hyperlink.set(
        qn('r:id'),
        r_id,
    )

    # Create a w:r element
    new_run = cast(BaseOxmlElement, OxmlElement('w:r'))

    # Create a new w:rPr element
    rPr = cast(BaseOxmlElement, OxmlElement('w:rPr'))
    # Create a w:rStyle element, note this currently does
    # not add the hyperlink style as its not in the default
    # template, I have left it here in case someone uses
    # one that has the style in it
    rStyle = cast(BaseOxmlElement, OxmlElement('w:rStyle'))
    rStyle.set(qn('w:val'), 'Hyperlink')

    # Join all the xml elements together add add the required text to the w:r element
    rPr.append(rStyle)
    new_run.append(rPr)
    new_run.text = text
    hyperlink.append(new_run)

    cast(BaseOxmlElement, paragraph._p).append(hyperlink)

    return hyperlink
