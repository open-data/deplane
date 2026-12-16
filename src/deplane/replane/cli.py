import os
from typing import Any, Dict, List, Tuple
from xmlrpc.client import boolean

import click
from docx import Document
from docx.document import Document as DocumentObject
from docx.oxml.ns import qn
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.error import CommentMark
from ruamel.yaml.scalarstring import FoldedScalarString, LiteralScalarString
from ruamel.yaml.tokens import CommentToken

from deplane.deplane.cli import DEFAULT_EXCEL_STYLES

DEV_DIRECTIVES = {
    'published_computed_field': ('published_resource_computed_field', True),
    'data_computed_field': ('data_input_computed_field', True),
    'no_template': ('import_template_include', False),
    'no_visible': ('visible_to_public', False),
    'org_meta': ('published_resource_computed_field', True),
}

FORMAT_TYPE = {  # convert Format Type to datastore_type
    'Integer': 'int',
    'Numeric': 'numeric',
    'Money': 'numeric',
    'Year': 'int',
    'Month': 'int',
    'Text': 'text',
    'Controlled List': '_text',
    'Text Array': '_text',
    'Date': 'date',
    'Timestamp': 'timestamp',
}

EXCEL_STYLES_MAPPING = {
    'Sheet Headings': 'excel_header_style',
    'Column Headings': 'excel_column_heading_style',
    'Example Rows': 'excel_example_style',
    'Required Cells': 'excel_edge_style',
    'Errored Cells': 'excel_error_style',
}

SEQUENCE_COMMENT = """
open_canada_id generation rule:
\t
    Assign unique _id across *all* records and so that (_id % 97) == CHANGE_ME
    These _id values are exported as open_canada_id in the combined csv dataset
\t
    The last two _id digits are check digits. Mod 97 prevents almost all numeric
    typos (Mod 97 is also used for international bank account check digits)
\t
    CHANGE_ME chosen only because:
        "CHANGE_ME", CHANGE_ME ≈ CHANGE_ME, CHANGE_ME ≈ CHANGE_ME
    open_canada_id values for other record types use values
    different than 45 so that open_canada_ids are unique across all record types
\t
    Use check digits from 03-99 because numbers ending in 00 look approximate,
    i.e. for all open_canada_id values (_id % 100) > 2
\t
NOTE: mapping is sequence name: modulo offset
\t
"""

EXTRA_FIELD_DIRECTIVES = [
    'datatables_col_class: col-lg',
    "excel_error_formula: 'OR({{default_formula}},ADD_MORE_VALIDATION)'",
    "js_error_eval: 'VALUE.length > 0 && ADD_MORE_VALIDATION'",
    "excel_required_formula: 'ADD_REQ_VALIDATION'"
    "js_required_eval: 'ADD_REQ_VALIDATION'",
]

DB_VALIDATION_STRINGS = {
    'REQUIRED': "errors := errors || required_error(NEW.{fid}, '{fid}');",
    'MAX_CHARS': """NEW.{fid} := trim_lead_trailing(NEW.{fid});
    errors := errors || max_char_error(NEW.{fid}, {limit}, '{fid}');""",
    'CHOICE': r"errors := errors || choice_error(NEW.{fid}, {{fid}}, '{fid}');",
    'MULTI_CHOICES': """crval := choices_clean_error(NEW.{fid}, {{fid}}, '{fid}');
    errors := errors || crval.error;
    NEW.{fid} := crval.clean;""",
}

EXTRA_DB_VALIDATION_FUNCS = [
    """errors := errors || both_languages_error(NEW.EN_FIELD,
'EN_FIELD', NEW.FR_FIELD, 'FR_FIELD');
""",
    "errors := errors || conditional_required_error(NEW.FIELD, 'FIELD');",
    """errors := errors ||  fiscal_year_error(NEW.FIELD, 'FIELD',
MIN:Optional[int4], MAX:Optional[int4]);
""",
]

TRIGGER_TEMPLATE = """DECLARE
    errors text[][] := '{{}}';
    crval RECORD;
    importing boolean NOT NULL := (SELECT EXISTS
        (SELECT 1 FROM datastore_app_context WHERE 'recombinant_import' = ANY(flags)));
BEGIN
    -- NOTE: always require primary keys
    __MAGIC__
    IF TG_OP = 'UPDATE' THEN
        errors := errors || required_error(NEW._id, '_id');
    END IF;

    IF errors = '{{}}' THEN
        IF NOT importing AND TG_OP = 'INSERT' THEN
           NEW._id := nextval({sequence_name}) * 100 + 99;
           NEW._id := NEW._id - (NEW._id - {sequence_modulo_offset}) % 97;
        END IF;
        RETURN NEW;
    END IF;
    RAISE EXCEPTION E'TAB-DELIMITED\t%', array_to_string(errors, E'\t');
END;
"""

# NOTE: see ckanext.recombinant.types:RecombinantGenoDict
#       (https://github.com/open-data/ckanext-recombinant/blob/master/ckanext/recombinant/types.py)
GENO_DIRECTIVE_ORDER = [
    # ckan
    'dataset_type',
    'target_dataset',
    # semantics
    'title',
    'shortname',
    'notes',
    'sidebar_extra_content',
    'guide_link',
    # misc
    'template_version',
    'template_updated',
    'portal_type',
    'collection',
    # datastore
    'datastore_create_sequences',
    'datastore_text_types',
    'resources',
    # excel
    'excel_header_style',  # Sheet Headings
    'excel_column_heading_style',  # Column Headings
    'excel_example_style',  # Example Rows
    'excel_edge_style',  # Required Cells
    'excel_error_style',  # Errored Cells
    'datatables_style',
]

# NOTE: see ckanext.recombinant.types:RecombinantChromoDict
#       (https://github.com/open-data/ckanext-recombinant/blob/master/ckanext/recombinant/types.py)
CHROMO_DIRECTIVE_ORDER = [
    # semantics
    'title',
    'resource_name',
    'published_resource_id',
    # capabilities
    'revision_table',
    'use_sequence',
    'edit_using__id',
    'create_form',
    'edit_form',
    'excel_template',
    'excel_vertical',
    # ds fields
    'fields',
    # datastore
    'datastore_primary_key',
    'org_specific_fields',
    'datastore_reference_table_only',
    'datastore_foreign_keys',
    'datastore_indexes',
    'datastore_constraint_error_templates',
    'datastore_constraint_errors',
    'custom_psql',
    'default_preview_sort',
    # triggers
    'triggers',
    'trigger_strings',
    'examples',
]

# NOTE: see ckanext.recombinant.types:RecombinantFieldDict
#       (https://github.com/open-data/ckanext-recombinant/blob/master/ckanext/recombinant/types.py)
FIELD_DIRECTIVE_ORDER = [
    # datastore
    'datastore_id',
    'datastore_type',
    # semantics
    'label',
    'description',
    'obligation',
    'occurrence',
    'format_type',
    'validation',
    # excel
    'excel_required',
    'excel_required_formula',
    'excel_error_formula',
    'excel_error_cell_filter_formula',
    'excel_full_text_choices',
    'excel_column_width',
    'excel_row_height',
    # webform
    'form_required',
    'js_required_eval',
    'js_error_eval',
    'form_choices_prefix_code',
    'form_snippet',
    'max_chars',
    'form_attrs',
    # javascript/datatables
    'datatables_full_text_choices',
    'datatables_col_class',
    'preview_class',
    # choices
    'choices',
    'choices_file',
    'choices_fiscal_year',
    'choices_reference_table',
    'choices_filter_query',
    'choices_suffix_filter',
    'choices_lookup',
    # dev
    'visible_to_public',
    'published_resource_computed_field',
    'import_template_include',
]


@click.command()
@click.argument('yaml_file', type=click.Path())
@click.argument('docx_file', type=click.Path())
@click.option(
    '-h',
    '--field-helpers',
    is_flag=True,
    help='Output extra field directives as comments below each '
    'field. Helpful for developing new Schemas.',
)
@click.option(
    '-s',
    '--skip-migration-raises',
    is_flag=True,
    help='Do not raise Exceptions on missing or changed field choices.',
)
@click.option('-l', '--max-line', default=88, help='Max line length to write to YAML')
def replane(  # noqa: C901
    yaml_file: str,
    docx_file: str,
    field_helpers: bool = False,
    skip_migration_raises: bool = False,
    max_line: int = 88,
):
    """
    Create YAML based on Data Element Profile docx
    """
    _yaml = YAML()
    _yaml.preserve_quotes = True
    _yaml.width = max_line
    new_geno = False
    if not os.path.exists(yaml_file):
        open(yaml_file, 'w').close()
    with open(yaml_file) as f:
        geno = _yaml.load(f)
    if geno is None:
        geno = CommentedMap()
        new_geno = True
    document = Document(docx_file)
    dep_dict, dep_titles, dep_styles = read_docx(document)
    dtype = dep_titles[0].lower().replace(' ', '_')
    dtitle = dep_titles[0]
    rtitles = dep_titles[1:]

    # build a new geno if empty YAML
    if 'dataset_type' not in geno:
        geno['dataset_type'] = dtype
    if 'target_dataset' not in geno:
        geno['target_dataset'] = dtype
    if 'title' not in geno:
        geno['title'] = dtitle
    if 'shortname' not in geno:
        geno['shortname'] = dtitle
    if 'notes' not in geno:
        geno['notes'] = dtitle
    if 'template_version' not in geno:
        geno['template_version'] = 3
    if 'portal_type' not in geno:
        geno['portal_type'] = 'CHANGE_ME'
    if 'collection' not in geno:
        geno['collection'] = 'CHANGE_ME'
    if new_geno and 'datastore_create_sequences' not in geno:
        geno['datastore_create_sequences'] = {f'{dtype}_seq': 'CHANGE_ME[INT]'}

    for _directive, val in dep_styles.items():
        geno[_directive] = val

    def _new_resource(_rtitle: str, _rname: str) -> CommentedMap:
        """
        Creates a blank resource in the Geno to insert docx field directives into.
        """
        return CommentedMap(
            {
                'title': _rtitle,
                'resource_name': _rname,
                'published_resource_id': 'CHANGE_ME',
                'use_sequence': f'{dtype}_seq',
                'edit_using__id': True,
                'create_form': True,
                'edit_form': True,
                'excel_template': True,
                'fields': [],
                'datastore_primary_key': ['CHANGE_ME'],
                'datastore_indexes': '',
                'default_preview_sort': 'CHANGE_ME',
                'triggers': [
                    {f'{rname}_trigger': 'CHANGE_ME'},
                    'update_record_modified_created_trigger',
                ],
                'trigger_strings': {
                    'required_error': 'This field must not be empty',
                },
                'examples': {
                    'record': {},
                    'filter_one': 'CHANGE_ME',
                    'sort': 'CHANGE_ME',
                },
            }
        )

    if 'resources' not in geno:
        geno['resources'] = []
        for rindex, rtitle in enumerate(rtitles, 1):
            rname = f'{dtype}_res_{rindex}'
            geno['resources'].append(_new_resource(rtitle, rname))
            click.echo(f'NEW RESOURCE: "{rtitle}" ({rname})')
    elif len(geno['resources']) != len(rtitles):
        click.echo(
            'WARNING: YAML has %s resources, but the DEP docx file has %s'
            % (len(geno['resources']), len(rtitles))
        )
        # check for new resources
        for i, rtitle in enumerate(rtitles):
            try:
                if rtitle == geno['resources'][i]['title']:
                    continue
            except IndexError:
                rname = f'{dtype}_res_{i + 1}'
                geno['resources'].append(_new_resource(rtitle, rname))
                click.echo(f'NEW RESOURCE: "{rtitle}" ({rname})')
                continue
        # check for deleted resources
        if len(geno['resources']) > len(rtitles):
            new_resources = []
            for i, r in enumerate(geno['resources']):
                try:
                    if r['title'] == rtitles[i]:
                        new_resources.append(r)
                except IndexError:
                    click.echo(
                        f'WARNING: "{r["title"]}" no longer exists '
                        'in DEP. Removing from Schema...'
                    )
                    pass
            geno['resources'] = new_resources

    for rindex, resource in enumerate(geno['resources']):
        # order the resource directives
        ordered_resource = CommentedMap()
        for key in CHROMO_DIRECTIVE_ORDER:
            if key in resource:
                ordered_resource[key] = resource[key]
        for key, value in resource.items():
            if key not in ordered_resource:
                ordered_resource[key] = value
        resource = ordered_resource
        # set resource comments
        if rindex > 0:
            resource.yaml_set_start_comment(comment='\n', indent=2)
        resource.yaml_set_comment_before_after_key('published_resource_id', before='\n')
        resource.yaml_set_comment_before_after_key('use_sequence', before='\n')
        resource.yaml_set_comment_before_after_key('edit_using__id', before='\n')
        resource.yaml_set_comment_before_after_key('fields', before='\n')
        resource.yaml_set_comment_before_after_key('datastore_primary_key', before='\n')
        resource.yaml_set_comment_before_after_key('default_preview_sort', before='\n')
        resource.yaml_set_comment_before_after_key('triggers', before='\n')
        resource.yaml_set_comment_before_after_key('trigger_strings', before='\n')
        resource.yaml_set_comment_before_after_key('examples', before='\n')
        geno['resources'][rindex] = resource

    # order the geno directives
    ordered_geno = CommentedMap()
    for key in GENO_DIRECTIVE_ORDER:
        if key in geno:
            ordered_geno[key] = geno[key]
    for key, value in geno.items():
        if key not in ordered_geno:
            ordered_geno[key] = value
    geno = ordered_geno
    # set geno comments
    geno.yaml_set_comment_before_after_key('title', before='\n')
    geno.yaml_set_comment_before_after_key('template_version', before='\n')
    geno.yaml_set_comment_before_after_key('portal_type', before='\n')
    geno.yaml_set_comment_before_after_key(
        'datastore_create_sequences', before=SEQUENCE_COMMENT
    )
    geno.yaml_set_comment_before_after_key('resources', before='\n')
    geno.yaml_set_comment_before_after_key('excel_header_style', before='\n')

    for rindex, resource in enumerate(geno['resources'], 1):
        rname = f'{dtype}_res_{rindex}'
        dep_fields = dep_dict.get(resource['title'], {})
        if not dep_fields:
            click.echo('Resource "%s" has not fields in the DEP' % resource['title'])
            continue
        existing_fields = {field['datastore_id']: field for field in resource['fields']}
        new_fields = CommentedSeq()
        magic_db_strings = []
        for index, (datastore_id, dep_field) in enumerate(dep_fields.items()):
            field = existing_fields.pop(datastore_id, None)
            if field is None:
                field = CommentedMap()
                field['datastore_id'] = datastore_id
                click.echo(f'NEW FIELD: {resource["title"]}: {datastore_id}')
            comments = dep_field.pop('YAML_COMMENTS', None)
            example = dep_field.pop('example', None)
            is_dev_field = False
            _magic_db_string = []
            if field['datastore_id'] in dep_fields:
                # update dev flags
                for _directive, _value in DEV_DIRECTIVES.values():
                    if _directive in dep_field:
                        is_dev_field = True
                        field[_directive] = dep_field[_directive]
                # update common keys
                for _directive in (
                    'label',
                    'description',
                    'obligation',
                    'occurrence',
                    'validation',
                    'excel_required',
                    'form_required',
                    'datastore_type',
                    'excel_full_text_choices',
                    'datatables_full_text_choices',
                    'form_choices_prefix_code',
                ):
                    if _directive in dep_field:
                        field[_directive] = dep_field[_directive]
                if field.get('excel_required') and not is_dev_field:
                    _magic_db_string.append(
                        DB_VALIDATION_STRINGS['REQUIRED'].format(
                            fid=field['datastore_id']
                        )
                    )
                # update FoldedScalarString directives
                if 'description' in dep_field:
                    # NOTE: double new line for python YAML + Markdown rendering quirks
                    field.yaml_add_eol_comment(
                        'NOTE: double newlines for Python YAML loading '
                        '+ Markdown rendering quirks',
                        key='description',
                    )
                    field['description'] = CommentedMap(
                        {
                            'en': FoldedScalarString(
                                dep_field['description']['en']
                                .replace('\n', '\n\n')
                                .replace('\\n', '\n\n')
                            ),
                            'fr': FoldedScalarString(
                                dep_field['description']['fr']
                                .replace('\n', '\n\n')
                                .replace('\\n', '\n\n')
                            ),
                        }
                    )
                # update max chars
                if 'max_chars' in dep_field:
                    field['max_chars'] = int(dep_field['max_chars'])
                    field.setdefault('form_attrs', CommentedMap())
                    field['form_attrs']['maxlength'] = int(dep_field['max_chars'])
                    if not is_dev_field:
                        _magic_db_string.append(
                            DB_VALIDATION_STRINGS['MAX_CHARS'].format(
                                fid=field['datastore_id'],
                                limit=int(dep_field['max_chars']),
                            )
                        )
                # update choices in choices_file
                if 'choices_file' in field and 'choices' in dep_field:
                    choices_dict = dep_field.pop('choices')
                    choices_file = (
                        os.path.dirname(yaml_file) + '/' + field['choices_file']
                    )
                    if os.path.isfile(choices_file):
                        with open(choices_file, encoding='utf-8') as f:
                            existing_choices = _yaml.load(f) or {}
                            validate_choices(
                                existing_choices, choices_dict, skip_migration_raises
                            )
                    with open(choices_file, 'w') as f:
                        _yaml.dump(choices_dict, f)
                # update in YAML choice dict
                elif 'choices' in dep_field:
                    choices_dict = dep_field.pop('choices')
                    if field.get('choices'):
                        validate_choices(
                            field['choices'], choices_dict, skip_migration_raises
                        )
                    field['choices'] = choices_dict
                if field.get('choices') and not is_dev_field:
                    if field.get('datastore_type') == '_text':
                        _magic_db_string.append(
                            DB_VALIDATION_STRINGS['MULTI_CHOICES'].format(
                                fid=field['datastore_id']
                            )
                        )
                    else:
                        _magic_db_string.append(
                            DB_VALIDATION_STRINGS['CHOICE'].format(
                                fid=field['datastore_id']
                            )
                        )
                # update examples
                if example:
                    examples = resource.get('examples', {})
                    record = examples.get('record')
                    if isinstance(record, dict):
                        record[datastore_id] = example
                # order the field directives
                ordered_field = CommentedMap()
                for key in FIELD_DIRECTIVE_ORDER:
                    if key in field:
                        ordered_field[key] = field[key]
                for key, value in field.items():
                    if key not in ordered_field:
                        ordered_field[key] = value
                field = ordered_field
                # update comments
                if comments:
                    if index == 0:
                        comments = comments.replace('\n', '')
                    field.yaml_set_start_comment(comment=comments, indent=2)
                if field_helpers and new_geno and not is_dev_field:
                    field.yaml_end_comment_extend(
                        [
                            CommentToken(f'# {line}\n', CommentMark(4))
                            for line in EXTRA_FIELD_DIRECTIVES
                        ]
                    )
                new_fields.append(field)
                if _magic_db_string and not is_dev_field:
                    magic_db_strings.append('\n    '.join(_magic_db_string) + '\n')
        for datastore_id, field in existing_fields.items():
            click.echo(f'WARNING: Field not found in DEP: {datastore_id}')
        resource['fields'] = new_fields
        if new_geno:
            for t in resource['triggers']:
                if isinstance(t, dict) and f'{rname}_trigger' in t:
                    t[f'{rname}_trigger'] = LiteralScalarString(
                        TRIGGER_TEMPLATE.replace(
                            '__MAGIC__', '\n    '.join(magic_db_strings)
                        )
                    )

    with open(yaml_file, 'w') as f:
        _yaml.dump(geno, f)


def read_docx(  # noqa: C901
    document: DocumentObject,
) -> Tuple[Dict[str, Any], List[str], Dict[str, Any]]:
    """
    Reads the generated DOCX from the deplane tool.
    """
    dep_fields = []
    dep_titles = []
    dep_comments = []
    resource_index = None
    for index, paragraph in enumerate(document.paragraphs):
        if (
            'Data Element Profile' in paragraph.text
            or 'Profil des éléments de données' in paragraph.text
        ):
            dep_titles.append(
                paragraph.text.replace('Data Element Profile', '')
                .replace('Profil des éléments de données', '')
                .replace('\n', '')
                .replace('\r', '')
            )
            continue
        if (
            not paragraph.text.startswith('1-')
            and not paragraph.text.startswith('2-')
            and not paragraph.text.startswith('3-')
        ):
            continue
        if paragraph.text.startswith(('1-1 ', '2-1 ', '3-1 ')):
            resource_index = int(paragraph.text[0]) - 1
            previous_paragraph = document.paragraphs[index - 1] if index > 0 else None
            if previous_paragraph:
                dep_titles.append(
                    previous_paragraph.text.replace('\n', '').replace('\r', '')
                )
        dep_comments.append((resource_index, '\nDEP: ' + paragraph.text.strip()))

    heading_index = 0
    developer_flags = []
    excel_styles_config = DEFAULT_EXCEL_STYLES
    for index, table in enumerate(document.tables):
        if index in [0, 1]:
            continue  # skip reference tables

        if index == 2:
            is_style_table = False
            for row_index, row in enumerate(table.rows):
                if row_index == 0:
                    # check to see if the table is a style one
                    if row.cells[0].text.strip() == 'Classification':
                        is_style_table = True
                        continue  # skip table headers
                    else:
                        break
                _directive = EXCEL_STYLES_MAPPING[str(row.cells[0].text).strip()]
                _cell = row.cells[1]
                shading = _cell._tc.get_or_add_tcPr().find(qn('w:shd'))
                bg_color = None
                if shading is not None:
                    _color = shading.get(qn('w:fill'))
                    if _color and _color != 'auto':
                        bg_color = f'FF{_color.upper()}'
                font_color = None
                for paragraph in _cell.paragraphs:
                    for run in paragraph.runs:
                        _color = run.font.color.rgb
                        if _color:
                            font_color = f'FF{str(_color).upper()}'
                if bg_color:
                    excel_styles_config[_directive]['PatternFill']['fgColor'] = bg_color
                if font_color:
                    excel_styles_config[_directive]['Font']['color'] = font_color
            if is_style_table:
                continue

        excel_styles_config['datatables_style'] = {
            'header': {
                'bgColor': excel_styles_config['excel_header_style']['PatternFill'][
                    'fgColor'
                ][-6:]
            },
            'select': {
                'bgColor': lighten_color(
                    excel_styles_config['excel_header_style']['PatternFill']['fgColor'][
                        -6:
                    ],
                    0.35,
                ),
                'fgColor': 333333,
            },
        }

        dep_field = {}
        is_options_table = False
        is_dev_table = False
        iter_jump = 0
        iter_max = 1
        iter_indx = ''

        for row_index, row in enumerate(table.rows):
            if row_index == 0:
                # check to see if the table is a developer one
                if row.cells[0].text.strip() == 'Developer Use Only':
                    developer_flags = [
                        flag.strip()
                        for flag in row.cells[1].text.split(',')
                        if flag.strip()
                    ]
                    is_dev_table = True
                    break
                # check to see if the table is a controlled list table
                if row.cells[0].text.strip() == 'Code':
                    is_options_table = True
                    iter_max = 2
                    dep_field['RES_INDEX'] = dep_fields[-1]['RES_INDEX']
                if row.cells[0].text.strip() == 'Attribute':
                    resource_index, comments = dep_comments[heading_index]
                    dep_field['YAML_COMMENTS'] = comments
                    dep_field['RES_INDEX'] = resource_index
                    dep_field['DEV_FLAGS'] = developer_flags
                    heading_index += 1
                    developer_flags = []
                continue  # skip table headers

            for cell in row.cells:
                if iter_jump > iter_max:
                    iter_jump = 0
                    iter_indx = ''
                if iter_jump == 0:
                    iter_indx = cell.text.strip()
                    iter_jump += 1
                    continue
                if is_options_table and iter_indx not in dep_field:
                    dep_field[iter_indx] = {'en': '', 'fr': ''}
                if iter_jump == 1:
                    if is_options_table:
                        dep_field[iter_indx]['en'] = cell.text.strip()
                    else:
                        dep_field[iter_indx] = cell.text.strip()
                    iter_jump += 1
                    continue
                if iter_jump == 2:
                    if is_options_table:
                        dep_field[iter_indx]['fr'] = cell.text.strip()
                    else:
                        dep_field[iter_indx] = cell.text.strip()
                    iter_jump += 1
                    continue

        if not is_dev_table:
            dep_fields.append(dep_field)

    dep_data_dict = {rtitle: {} for rtitle in dep_titles[1:]}
    last_field_id = {}
    for index, dep_field in enumerate(dep_fields):
        resource_index = dep_field.pop('RES_INDEX')
        resource_title = dep_titles[resource_index + 1]
        if 'ID' not in dep_field:
            # this is a choices dict, add to previous field
            field_id = last_field_id[resource_index]
            dep_data_dict[resource_title][field_id]['choices'] = dep_field
            if 'excel_full_text_choices' not in dep_data_dict[resource_title][field_id]:
                dep_data_dict[resource_title][field_id]['excel_full_text_choices'] = (
                    False
                )
            if (
                'datatables_full_text_choices'
                not in dep_data_dict[resource_title][field_id]
            ):
                dep_data_dict[resource_title][field_id][
                    'datatables_full_text_choices'
                ] = False
            if (
                'form_choices_prefix_code'
                not in dep_data_dict[resource_title][field_id]
            ):
                dep_data_dict[resource_title][field_id]['form_choices_prefix_code'] = (
                    True
                )
            continue
        field_id = dep_field['ID']
        last_field_id[resource_index] = field_id
        field_data = {}
        if 'YAML_COMMENTS' in dep_field:
            field_data['YAML_COMMENTS'] = dep_field['YAML_COMMENTS']
        if 'DEV_FLAGS' in dep_field:
            dev_flags = dep_field.pop('DEV_FLAGS')
            for flag in dev_flags:
                if flag not in DEV_DIRECTIVES:
                    click.echo(f'WARNING: Unknown developer flag "{flag}"')
                    continue
                field_data[DEV_DIRECTIVES[flag][0]] = DEV_DIRECTIVES[flag][1]
        if dep_field.get('Example Value'):
            field_data['example'] = dep_field['Example Value']
        if dep_field.get('Field Name EN') and dep_field.get('Field Name FR'):
            field_data['label'] = {
                'en': dep_field['Field Name EN'],
                'fr': dep_field['Field Name FR'],
            }
        if dep_field.get('Description EN') and dep_field.get('Description FR'):
            field_data['description'] = {
                'en': dep_field['Description EN'],
                'fr': dep_field['Description FR'],
            }
        is_conditional = False
        for f in ('Obligation', 'Obligation EN', 'Obligation FR'):
            if 'conditional' not in str(dep_field.get(f, '')).lower():
                continue
            is_conditional = True
        if dep_field.get('Obligation') and not dep_field.get('Obligation EN'):
            dep_field['Obligation EN'] = (
                'Conditional' if is_conditional else dep_field['Obligation']
            )
        if dep_field.get('Obligation') and not dep_field.get('Obligation FR'):
            dep_field['Obligation FR'] = (
                'Conditionnel' if is_conditional else dep_field['Obligation']
            )
        if dep_field.get('Obligation EN') and dep_field.get('Obligation FR'):
            field_data['obligation'] = {
                'en': dep_field['Obligation EN'],
                'fr': dep_field['Obligation FR'],
            }
        is_required = str(dep_field.get('Obligation EN', '')).strip() == 'Mandatory'
        field_data['excel_required'] = is_required
        field_data['form_required'] = is_required
        if dep_field.get('Occurrence'):
            field_data['occurrence'] = dep_field['Occurrence']
        if dep_field.get('Format Type'):
            field_data['datastore_type'] = FORMAT_TYPE.get(
                str(dep_field['Format Type']).strip(), 'UNKNOWN DATA TYPE'
            )
        if dep_field.get('Validation EN') and dep_field.get('Validation FR'):
            field_data['validation'] = {
                'en': dep_field['Validation EN'],
                'fr': dep_field['Validation FR'],
            }
        if dep_field.get('Character Limit'):
            field_data['max_chars'] = dep_field['Character Limit']
        dep_data_dict[resource_title][field_id] = field_data
    return dep_data_dict, dep_titles, excel_styles_config


def lighten_color(hex_color: str, amount: float = 0.5) -> str:
    """
    Lighten a hex colour by blending it with white
    """
    hex_color = hex_color.lstrip('#')[-6:]
    rgb = [int(hex_color[i : i + 2], 16) for i in (0, 2, 4)]
    lightened = [round(c + (255 - c) * amount) for c in rgb]
    return ''.join(f'{c:02X}' for c in lightened)


def validate_choices(
    existing: Dict[str, Any], updated: Dict[str, Any], only_log: boolean = False
):
    """
    Ensure existing choice codes and labels have not changed.
    """
    for code, labels in existing.items():
        if code not in updated:
            if only_log:
                click.echo(
                    f'WARNING: Choice "{code}" was removed. '
                    'This requires a data migration.'
                )
                continue
            raise ValueError(
                f'Choice "{code}" was removed. This requires a data migration.'
            )
        for lang, label in labels.items():
            if lang not in updated[code]:
                if only_log:
                    click.echo(
                        f'WARNING: Choice "{code}" is missing its "{lang}" label.'
                    )
                    continue
                raise ValueError(f'Choice "{code}" is missing its "{lang}" label.')
            if updated[code][lang] != label:
                if only_log:
                    click.echo(
                        f'WARNING: Choice "{code}" ({lang}) was modified: '
                        f'"{label}" -> "{updated[code][lang]}". This '
                        'requires a data migration.'
                    )
                    continue
                raise ValueError(
                    f'Choice "{code}" ({lang}) was modified: '
                    f'"{label}" -> "{updated[code][lang]}". '
                    'This requires a data migration.'
                )
