<img alt="skydiver" src="assets/8-parachute-skydiver-silhouette-5.png" align="right" />

deplane
=======

Generate a Data Element Profile docx file based on a
[ckanext-recombinant](https://github.com/open-data/ckanext-recombinant)
schema. A Data Element Profile docx file is easier for users to
understand, share and edit than the ckanext-recombinant JSON/YAML
schema and choice files that it represents.

Installation
------------

Install `deplane` and its dependencies into a Python virtual environment:

```
npm install
npm run setup
```

Confirm that `deplane` is installed in the Python virtual environment:

```
uv run which deplane
```

Usage
-----

```
$ uv run deplane <lang[en|fr]> <pd_type> <filename.docx>
```

e.g.
```
$ uv run deplane fr consultations consultations-fr.docx
```

<img alt="skydiver" src="assets/yaml_logo_c.png" align="left" />

replane
=======

Reverse engineers the deplane process, transforming a Data Element Profile docx file back into a Recombinant Schema YAML file. Note that the replane tool only works with the English versions of the DEPs.

Replane handles text changes to:
- Field Names
- Descriptions
- Obligations (semantic descriptions)
- Occurrences (semantic descriptions)
- Validations (semantic descriptions)
- Character Limits (semantic descriptions)

It will handle any changes to choice lists, raising an exception if a choice value is removed/modified as this would entail a data migration. For fields which use `choices_file`, the respective YAML file would be updated.

It will also add field comments with the heading from the DEP. E.g. `# DEP: 1-1 Reference Number`

The tool attempts to preserve any formatting and inline comments.

It does *NOT* update:
- any triggers
- any Excel formulae

It has the capability of adding new Schemas from scratch. So if the given YAML file does not exist or is empty, it will generate a full Recombinant Geno and Chromo for each Resource from the DEP docx file. This heavily lowers human interaction for creating a new Schema. It also has the capability of adding new fields to existing Resource Schemas. If generating a brand new Schema, it *WILL* generate some basic pSQL trigger code.

The replane tool also orders all of the directives in the Schema's Geno level, Chromo level, and Field level. This helps organize and normalize all of the Schemas.

Usage
-----

```
$ uv run replane <yaml/file/path.yaml> <dep/docx/path.docx> --max-line|-l <INT:Optional (default: 88)>
```

e.g.
```
$ uv run replane src/ckanext-canada/ckanext/canada/tables/travelq.yaml dep/travelq-en.docx
```
