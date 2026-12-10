import os
from typing import Any, Dict, List, Tuple

import click
from docx import Document
from docx.document import Document as DocumentObject
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.scalarstring import FoldedScalarString


@click.command()
@click.argument('yaml_file', type=click.Path())
@click.argument('docx_file', type=click.Path())
@click.option('-l', '--max-line', default=88, help='Max line length to write to YAML')
def replane(yaml_file: str, docx_file: str, max_line: int = 88):  # noqa: C901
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
    dep_dict, dep_titles = read_docx(document)
    dtype = dep_titles[0].lower().replace(' ', '_')
    dtitle = dep_titles[0]
    rtitles = dep_titles[1:]

    # build a new geno if empty YAML
    if 'dataset_type' not in geno:
        geno['dataset_type'] = dtype
    if 'target_dataset' not in geno:
        geno['target_dataset'] = dtype
    if 'title' not in geno:
        geno.yaml_set_comment_before_after_key('title', before='\n')
        geno['title'] = dtitle
    if 'shortname' not in geno:
        geno['shortname'] = dtitle
    if 'notes' not in geno:
        geno['notes'] = dtitle
    if 'template_version' not in geno:
        geno.yaml_set_comment_before_after_key('template_version', before='\n')
        geno['template_version'] = 3
    if 'portal_type' not in geno:
        geno.yaml_set_comment_before_after_key('title', before='\n')
        geno['portal_type'] = 'CHANGE_ME'
    if 'collection' not in geno:
        geno['collection'] = 'CHANGE_ME'
    if new_geno and 'datastore_create_sequences' not in geno:
        geno.yaml_set_comment_before_after_key(
            'datastore_create_sequences', before='\n'
        )
        geno['datastore_create_sequences'] = {f'{dtype}_seq': 'CHANGE_ME[INT]'}
    if 'resources' not in geno:
        geno.yaml_set_comment_before_after_key('resources', before='\n')
        geno['resources'] = []
        for rtitle in rtitles:
            rname = rtitle.lower().replace(' ', '_')
            resource = CommentedMap()
            resource['title'] = rtitle
            resource['resource_name'] = rname
            resource.yaml_set_comment_before_after_key(
                'published_resource_id', before='\n'
            )
            resource['published_resource_id'] = 'CHANGE_ME'
            resource.yaml_set_comment_before_after_key('use_sequence', before='\n')
            resource['use_sequence'] = f'{dtype}_seq'
            resource.yaml_set_comment_before_after_key('edit_using__id', before='\n')
            resource['edit_using__id'] = True
            resource['create_form'] = True
            resource['edit_form'] = True
            resource['excel_template'] = True
            resource.yaml_set_comment_before_after_key('fields', before='\n')
            resource['fields'] = []
            resource.yaml_set_comment_before_after_key(
                'datastore_primary_key', before='\n'
            )
            resource['datastore_primary_key'] = ['CHANGE_ME']
            resource['datastore_indexes'] = ''
            resource.yaml_set_comment_before_after_key(
                'default_preview_sort', before='\n'
            )
            resource['default_preview_sort'] = 'CHANGE_ME'
            resource.yaml_set_comment_before_after_key('triggers', before='\n')
            resource['triggers'] = [
                {f'{rname}_trigger': 'CHANGE_ME'},
                'update_record_modified_created_trigger',
            ]
            resource.yaml_set_comment_before_after_key('trigger_strings', before='\n')
            resource['trigger_strings'] = {
                'required_error': 'This field must not be empty',
            }
            resource.yaml_set_comment_before_after_key('examples', before='\n')
            resource['examples'] = {
                'record': 'CHANGE_ME',
                'filter_one': 'CHANGE_ME',
                'sort': 'CHANGE_ME',
            }
            geno['resources'].append(resource)

    # FIXME: if the YAML.load loads a geno, it assumes that it has all of the resources,
    #        but does not handle new resources. check len(rtitles)
    #        to len(geno['resources'])???
    for resource in geno['resources']:
        dep_fields = dep_dict.get(resource['title'], {})
        if not dep_fields:
            click.echo('Resource "%s" has not fields in the DEP' % resource['title'])
            continue
        existing_fields = {field['datastore_id']: field for field in resource['fields']}
        new_fields = CommentedSeq()
        for index, (datastore_id, dep_field) in enumerate(dep_fields.items()):
            field = existing_fields.pop(datastore_id, None)
            if field is None:
                field = CommentedMap()
                field['datastore_id'] = datastore_id
                click.echo(f'NEW FIELD: {resource["title"]}: {datastore_id}')
            comments = dep_field.pop('YAML_COMMENTS', None)
            example = dep_field.pop('example', None)
            if field['datastore_id'] in dep_fields:
                # update common keys
                for _directive in (
                    'label',
                    'description',
                    'obligation',
                    'occurrence',
                    'validation',
                    'max_chars',
                ):
                    if _directive in dep_field:
                        field[_directive] = dep_field[_directive]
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
                    field.setdefault('form_attrs', CommentedMap())
                    field['form_attrs']['maxlength'] = dep_field['max_chars']
                # TODO: check to make sure no choice values were removed/modified.
                #       raise an Exception if they were, as that would mean
                #       a data migration.
                # update choices in choices_file
                if 'choices_file' in field and 'choices' in dep_field:
                    choices_dict = dep_field.pop('choices')
                    choices_file = (
                        os.path.dirname(yaml_file) + '/' + field['choices_file']
                    )
                    with open(choices_file, 'w') as f:
                        _yaml.dump(choices_dict, f)
                # update in YAML choice dict
                elif 'choices' in dep_field:
                    choices_dict = dep_field.pop('choices')
                    field['choices'] = choices_dict
                # update examples
                if example:
                    examples = resource.get('examples', {})
                    record = examples.get('record')
                    if isinstance(record, dict):
                        record[datastore_id] = example
                # update comments
                if comments:
                    if index == 0:
                        comments = comments.replace('\n', '')
                    field.yaml_set_start_comment(comment=comments, indent=2)
                new_fields.append(field)
        for datastore_id, field in existing_fields.items():
            click.echo(f'WARNING: Field not found in DEP: {datastore_id}')
        resource['fields'] = new_fields

    with open(yaml_file, 'w') as f:
        _yaml.dump(geno, f)


def read_docx(document: DocumentObject) -> Tuple[Dict[str, Any], List[str]]:  # noqa: C901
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
    for index, table in enumerate(document.tables):
        if index in [0, 1]:
            continue  # skip reference tables

        dep_field = {}
        is_options_table = False
        iter_jump = 0
        iter_max = 1
        iter_indx = ''

        for row_index, row in enumerate(table.rows):
            if row_index == 0:
                # check to see if the table is a controlled list table
                if row.cells[0].text.strip() == 'Code':
                    is_options_table = True
                    iter_max = 2
                    dep_field['RES_INDEX'] = dep_fields[-1]['RES_INDEX']
                if row.cells[0].text.strip() == 'Attribute':
                    resource_index, comments = dep_comments[heading_index]
                    dep_field['YAML_COMMENTS'] = comments
                    dep_field['RES_INDEX'] = resource_index
                    heading_index += 1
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
            continue
        field_id = dep_field['ID']
        last_field_id[resource_index] = field_id
        field_data = {}
        if 'YAML_COMMENTS' in dep_field:
            field_data['YAML_COMMENTS'] = dep_field['YAML_COMMENTS']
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
        if dep_field.get('Obligation EN') and dep_field.get('Obligation FR'):
            field_data['obligation'] = {
                'en': dep_field['Obligation EN'],
                'fr': dep_field['Obligation FR'],
            }
        if dep_field.get('Occurrence'):
            field_data['occurrence'] = dep_field['Occurrence']
        if dep_field.get('Validation EN') and dep_field.get('Validation FR'):
            field_data['validation'] = {
                'en': dep_field['Validation EN'],
                'fr': dep_field['Validation FR'],
            }
        if dep_field.get('Character Limit'):
            field_data['max_chars'] = dep_field['Character Limit']
        dep_data_dict[resource_title][field_id] = field_data
    return dep_data_dict, dep_titles
