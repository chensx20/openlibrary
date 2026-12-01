import pytest
from lxml import etree
from pymarc import Field, Record, record_to_xml

from openlibrary.catalog.marc.marc_binary import MarcBinary
from openlibrary.catalog.marc.marc_xml import BadSubtag, MarcXml
from openlibrary.catalog.marc.parse import (
    FIELDS_WANTED,
    read_author_person,
    read_edition,
    read_publisher,
    read_title,
)


@pytest.fixture(params=['xml', 'binary'])
def make_record(request):
    def make(fields):
        record = Record(force_utf8=True)
        for tag, subfields in fields:
            record.add_field(Field(tag, [' ', ' '], subfields))
        if request.param == 'xml':
            return MarcXml(etree.fromstring(record_to_xml(record, namespace=True)))
        return MarcBinary(record.as_marc())

    return make


@pytest.mark.parametrize('tag', ['245', '740'])
@pytest.mark.parametrize('reader', [read_title, read_edition])
@pytest.mark.parametrize('distractor', [False, True])
def test_selected_title(make_record, tag, reader, distractor):
    fields = [(tag, ['a', 'Source title /', '6', '880-01'])]
    if distractor:
        wrong_tag = '245' if tag == '740' else '740'
        fields.append(('880', ['6', f'{wrong_tag}-01', 'a', 'Wrong title']))
    fields.append(('880', ['6', f'{tag}-01/$1', 'a', 'Alternate title']))
    rec = make_record(fields)
    rec.build_fields(FIELDS_WANTED)
    assert reader(rec) == {
        'title': 'Alternate title',
        'other_titles': ['Source title'],
    }
    assert rec.get_fields(tag)[0].get_subfield_values(['a', '6']) == [
        'Source title /',
        '880-01',
    ]


@pytest.mark.parametrize('reader', [read_title, read_edition])
def test_740_wrong_tag_only(make_record, reader):
    rec = make_record(
        [
            ('740', ['a', 'Source title /', '6', '880-01']),
            ('880', ['6', '245-01/$1', 'a', 'Wrong title']),
        ]
    )
    rec.build_fields(FIELDS_WANTED)
    expected = {'title': 'Source title'}
    if reader is read_edition:
        expected['other_titles'] = ['Source title /']
    assert reader(rec) == expected


@pytest.mark.parametrize('reader', [read_title, read_edition])
def test_245_precedence(make_record, reader):
    rec = make_record(
        [
            ('740', ['a', 'Added title', '6', '880-01']),
            ('245', ['a', 'Main title', '6', '880-01']),
            ('880', ['6', '740-01', 'a', 'Added alternate']),
            ('880', ['6', '245-01', 'a', 'Main alternate']),
        ]
    )
    rec.build_fields(FIELDS_WANTED)
    assert reader(rec) == {'title': 'Main alternate', 'other_titles': ['Main title']}


@pytest.mark.parametrize(
    'source',
    [
        '',
        ' ',
        '880',
        '880-1',
        '880-010',
        '880-01x',
        '245-01',
        'x880-01',
        '880-01/',
        '880-01/ ',
        '880-01/$1/',
        '880-01//$1',
    ],
)
def test_invalid_source_preserves_title(make_record, source):
    rec = make_record(
        [
            ('245', ['a', 'Source title', '6', source]),
            ('880', ['6', '245-01', 'a', 'Alternate title']),
        ]
    )
    rec.build_fields(FIELDS_WANTED)
    assert read_title(rec) == {'title': 'Source title'}
    assert rec.get_linkage('245', source) is None


@pytest.mark.parametrize(
    'source,candidate',
    [
        ('880-01', '245-01'),
        ('880-01/$1', '245-01'),
        ('880-01', '245-01/$1'),
        ('880-01 /$1/r', '245-01 /$1/r'),
    ],
)
def test_suffixes_and_invalid_candidates(make_record, source, candidate):
    rec = make_record(
        [
            ('245', ['a', 'Source title', '6', source]),
            ('880', ['a', 'Missing linkage']),
            ('880', ['6', '', 'a', 'Empty linkage']),
            ('880', ['6', '245-010', 'a', 'Long occurrence']),
            ('880', ['6', '245-01x', 'a', 'Trailing junk']),
            ('880', ['6', '245-01/', 'a', 'Empty suffix']),
            ('880', ['6', '245-02', 'a', 'Other occurrence']),
            ('880', ['6', '740-01', 'a', 'Other tag']),
            ('880', ['6', candidate, 'a', 'Alternate title']),
            ('880', ['6', candidate, 'a', 'Later duplicate']),
        ]
    )
    for cache in [False, True]:
        if cache:
            rec.build_fields(FIELDS_WANTED)
            assert rec.get_fields('880') == []
        linked = rec.get_linkage('245', source)
        assert linked.rec is rec
        assert linked.get_subfield_values(['a']) == ['Alternate title']
    assert read_title(rec) == {
        'title': 'Alternate title',
        'other_titles': ['Source title'],
    }


def test_distinct_and_dangling_occurrences(make_record):
    rec = make_record(
        [
            ('880', ['6', '245-02', 'a', 'Second']),
            ('880', ['6', '245-01', 'a', 'First']),
        ]
    )
    assert rec.get_linkage('245', '880-01').get_subfield_values(['a']) == ['First']
    assert rec.get_linkage('245', '880-02').get_subfield_values(['a']) == ['Second']
    assert rec.get_linkage('245', '880-03') is None


def test_first_subfield_only(make_record):
    rec = make_record(
        [
            ('245', ['a', 'Source title', '6', '', '6', '880-01']),
            ('100', ['a', 'Source name', '6', '', '6', '880-01']),
            ('880', ['6', '245-01', 'a', 'Alternate title']),
            ('880', ['6', '100-01', 'a', 'Alternate name']),
            ('880', ['6', '', '6', '700-01', 'a', 'Wrong name']),
            ('880', ['6', '700-01', 'a', 'Right name']),
        ]
    )
    rec.build_fields(FIELDS_WANTED)
    assert read_title(rec) == {'title': 'Source title'}
    assert read_author_person(rec.get_fields('100')[0]) == {
        'name': 'Source name',
        'entity_type': 'person',
        'personal_name': 'Source name',
    }
    assert rec.get_linkage('700', '880-01').get_subfield_values(['a']) == ['Right name']


@pytest.mark.parametrize('tag', ['100', '700', '720'])
def test_person_source_metadata(make_record, tag):
    rec = make_record(
        [
            (
                tag,
                [
                    'a',
                    'Source name,',
                    'b',
                    'II',
                    'c',
                    'Sir',
                    'd',
                    '1900-1980',
                    'e',
                    'author',
                    '6',
                    '880-03 /$1',
                ],
            ),
            ('880', ['a', 'Missing linkage']),
            ('880', ['6', '100-04', 'a', 'Wrong occurrence']),
            ('880', ['6', '245-03', 'a', 'Wrong tag']),
            ('880', ['6', f'{tag}-03/$1/r', 'a', 'Alternate name', 'd', '2000-']),
        ]
    )
    rec.build_fields(FIELDS_WANTED)
    field = rec.get_fields(tag)[0]
    before = list(field.get_all_subfields())
    assert read_author_person(field, tag) == {
        'name': 'Source name II Sir',
        'personal_name': 'Source name',
        'entity_type': 'person',
        'numeration': 'II',
        'title': 'Sir',
        'birth_date': '1900',
        'death_date': '1980',
        'role': 'author',
        'alternate_names': ['Alternate name'],
    }
    assert list(field.get_all_subfields()) == before


@pytest.mark.parametrize('source_subtitle', [True, False])
def test_title_metadata(make_record, source_subtitle):
    source = ['a', 'Source title', 'c', 'Source author.', 'h', '[book]', '6', '880-01']
    if source_subtitle:
        source += ['b', 'Source subtitle :']
    rec = make_record(
        [
            ('245', source),
            ('880', ['6', '245-01', 'a', 'Alternate title', 'b', 'Alternate subtitle']),
        ]
    )
    rec.build_fields(FIELDS_WANTED)
    assert read_title(rec) == {
        'title': 'Alternate title',
        'other_titles': ['Source title'],
        'subtitle': 'Source subtitle' if source_subtitle else 'Alternate subtitle',
        'by_statement': 'Source author',
        'physical_format': '[book]',
    }


@pytest.mark.parametrize('occurrence', ['00', '01', '99'])
def test_publisher_unassociated(make_record, occurrence):
    rec = make_record(
        [
            ('245', ['a', 'Title']),
            ('880', ['a', 'Missing linkage']),
            ('880', ['6', '260-010', 'b', 'Invalid publisher']),
            ('880', ['6', '264-01', 'b', 'Wrong tag']),
            ('880', ['6', f'260-{occurrence} /$1', 'a', 'Place :', 'b', 'Publisher,']),
            ('880', ['6', '260-02', 'b', 'Later publisher']),
        ]
    )
    assert read_edition(rec) == {
        'title': 'Title',
        'publishers': ['Publisher'],
        'publish_places': ['Place'],
    }


@pytest.mark.parametrize(
    'fields',
    [
        [],
        [('880', ['6', '245-01', 'a', 'Other'])],
        [('880', ['6', '260-010', 'b', 'Invalid publisher'])],
        [('880', ['b', 'Missing linkage'])],
    ],
)
def test_no_publisher(make_record, fields):
    rec = make_record([('245', ['a', 'Title'])] + fields)
    assert read_edition(rec) == {'title': 'Title'}
    assert read_publisher(rec) is None


@pytest.mark.parametrize('include_260', [False, True])
def test_publisher_precedence(make_record, include_260):
    fields = [
        ('264', ['b', 'First 264']),
        ('264', ['b', 'Second 264']),
        ('880', ['6', '260-00', 'b', 'Alternate publisher']),
    ]
    if include_260:
        fields += [('260', ['b', 'First 260']), ('260', ['b', 'Second 260'])]
    rec = make_record(fields)
    rec.build_fields(FIELDS_WANTED)
    assert read_publisher(rec) == {
        'publishers': ['First 260', 'Second 260'] if include_260 else ['First 264']
    }


@pytest.mark.parametrize('encoding', ['utf8', 'marc8'])
def test_binary_encoding_parity(encoding):
    # MARC-8 places the acute accent before its base character.
    title = b'Caf\xc3\xa9' if encoding == 'utf8' else b'Caf\xe2e'
    record = Record(force_utf8=True)
    record.add_field(Field('245', [' ', ' '], ['a', 'Source', '6', '880-01']))
    record.add_field(Field('880', [' ', ' '], ['6', '245-01/$1', 'a', 'CAFE']))
    # Keep byte offsets valid by using a same-length placeholder for each encoding.
    record.fields[1].subfields[-1] = 'X' * len(title)
    data = record.as_marc().replace(b'X' * len(title), title)
    if encoding == 'marc8':
        data = data[:9] + b' ' + data[10:]
    assert read_edition(MarcBinary(data)) == {
        'title': 'Caf\u00e9',
        'other_titles': ['Source'],
    }


def test_unicode_xml_binary_parity(make_record):
    rec = make_record(
        [
            ('245', ['a', 'Source', '6', '880-01']),
            ('100', ['a', 'Source name', '6', '880-02']),
            ('880', ['6', '245-01/$1', 'a', '\u65e5\u672c\u306e\u8336\u66f8']),
            ('880', ['6', '100-02/$1', 'a', 'Caf\u00e9']),
        ]
    )
    assert read_edition(rec) == {
        'title': '\u65e5\u672c\u306e\u8336\u66f8',
        'other_titles': ['Source'],
        'authors': [
            {
                'name': 'Source name',
                'personal_name': 'Source name',
                'entity_type': 'person',
                'alternate_names': ['Caf\u00e9'],
            }
        ],
    }


@pytest.mark.parametrize('linkages', [[], ['6', ''], ['6', '880-02']])
def test_unlinked_source_preservation(make_record, linkages):
    rec = make_record(
        [
            ('245', ['a', 'Source title'] + linkages),
            ('100', ['a', 'Source name'] + linkages),
            ('880', ['6', '245-01', 'a', 'Alternate title']),
            ('880', ['6', '100-01', 'a', 'Alternate name']),
        ]
    )
    assert read_edition(rec) == {
        'title': 'Source title',
        'authors': [
            {
                'name': 'Source name',
                'personal_name': 'Source name',
                'entity_type': 'person',
            }
        ],
    }


def test_linked_title_without_a_and_other_titles_policy(make_record):
    rec = make_record(
        [
            ('245', ['a', 'Source title', '6', '880-01']),
            ('246', ['a', 'Other title']),
            ('880', ['6', '245-01', 'b', 'Alternate subtitle']),
        ]
    )
    assert read_edition(rec) == {
        'title': '',
        'other_titles': ['Source title'],
        'subtitle': 'Alternate subtitle',
    }


def test_xml_structural_errors_propagate():
    rec = MarcXml(
        etree.fromstring(
            b'''
        <record xmlns="http://www.loc.gov/MARC21/slim">
          <datafield tag="880" ind1=" " ind2=" ">
            <subfield code="">245-01</subfield>
          </datafield>
        </record>
    '''
        )
    )
    with pytest.raises(BadSubtag):
        rec.get_linkage('245', '880-01')


def test_binary_encoding_errors_propagate():
    record = Record(force_utf8=True)
    record.add_field(Field('880', [' ', ' '], ['6', '245-01']))
    rec = MarcBinary(record.as_marc().replace(b'245-01', b'245-\xff1'))
    with pytest.raises(UnicodeDecodeError):
        rec.get_linkage('245', '880-01')
