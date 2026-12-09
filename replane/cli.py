import os
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.scalarstring import FoldedScalarString
import click
from docx import Document

from replane.engineer import read_docx


@click.command()
@click.argument('yaml_file', type=click.Path())
@click.argument('docx_file', type=click.Path())
@click.option('-l', '--max-line', default=88,
              help='Max line length to write to YAML')
def cli(yaml_file, docx_file, max_line=88):
    """
    Create YAML based on Data Element Profile docx
    """
    cli_impl(yaml_file, docx_file, max_line=max_line)


def cli_impl(yaml_file, docx_file, max_line=88):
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
        geno.yaml_set_comment_before_after_key('datastore_create_sequences', before='\n')
        geno['datastore_create_sequences'] = {
            f'{dtype}_seq': 'CHANGE_ME[INT]'
        }
    if 'resources' not in geno:
        geno.yaml_set_comment_before_after_key('resources', before='\n')
        geno['resources'] = []
        for rtitle in rtitles:
            rname = rtitle.lower().replace(' ', '_')
            resource = CommentedMap()
            resource['title'] = rtitle
            resource['resource_name'] = rname
            resource.yaml_set_comment_before_after_key('published_resource_id', before='\n')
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
            resource.yaml_set_comment_before_after_key('datastore_primary_key', before='\n')
            resource['datastore_primary_key'] = ['CHANGE_ME']
            resource['datastore_indexes'] = ''
            resource.yaml_set_comment_before_after_key('default_preview_sort', before='\n')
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
    #        but does not handle new resources. check len(rtitles) to len(geno['resources'])???
    for resource in geno['resources']:
        dep_fields = dep_dict.get(resource['title'], {})
        if not dep_fields:
            click.echo('Resource "%s" has not fields in the DEP' % resource['title'])
            continue
        existing_fields = {
            field['datastore_id']: field
            for field in resource['fields']
        }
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
                for _directive in ('label', 'description', 'obligation',
                                   'occurrence', 'validation', 'max_chars'):
                    if _directive in dep_field:
                        field[_directive] = dep_field[_directive]
                # update FoldedScalarString directives
                if 'description' in dep_field:
                    # NOTE: double new line for python YAML + Markdown rendering quirks
                    field.yaml_add_eol_comment(
                        'NOTE: double newlines for Python YAML loading + Markdown rendering quirks',
                        key='description'
                    )
                    field['description'] = CommentedMap({
                        'en': FoldedScalarString(dep_field['description']['en'].replace('\n', '\n\n').replace('\\n', '\n\n')),
                        'fr': FoldedScalarString(dep_field['description']['fr'].replace('\n', '\n\n').replace('\\n', '\n\n')),
                    })
                # update max chars
                if 'max_chars' in dep_field:
                    field.setdefault('form_attrs', CommentedMap())
                    field['form_attrs']['maxlength'] = dep_field['max_chars']
                # TODO: check to make sure no choice values were removed/modified.
                #       raise an Exception if they were, as that would mean a data migration.
                # update choices in choices_file
                if 'choices_file' in field and 'choices' in dep_field:
                    choices_dict = dep_field.pop('choices')
                    choices_file = os.path.dirname(yaml_file) + '/' + field['choices_file']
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
        