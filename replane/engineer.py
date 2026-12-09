def read_docx(document):
    """
    :param document: docx document object
    """
    dep_fields = []
    dep_titles = []
    dep_comments = []
    resource_index = None
    for index, paragraph in enumerate(document.paragraphs):
        if 'Data Element Profile' in paragraph.text or 'Profil des éléments de données' in paragraph.text:
            dep_titles.append(paragraph.text.replace('Data Element Profile', '')
                                            .replace('Profil des éléments de données', '')
                                            .replace('\n', '').replace('\r', ''))
            continue
        if not paragraph.text.startswith('1-') and not paragraph.text.startswith('2-') and not paragraph.text.startswith('3-'):
            continue
        if paragraph.text.startswith(('1-1 ', '2-1 ', '3-1 ')):
            resource_index = int(paragraph.text[0]) - 1
            previous_paragraph = document.paragraphs[index - 1] if index > 0 else None
            if previous_paragraph:
                dep_titles.append(previous_paragraph.text.replace('\n', '').replace('\r', ''))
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