import re

re_isbn = re.compile(r'([^ ()]+[\dX])(?: \((?:v\. (\d+)(?: : )?)?(.*)\))?')
# handle ISBN like: 1402563884c$26.95
re_isbn_and_price = re.compile(r'^([-\d]+X?)c\$[\d.]+$')
re_linkage = re.compile(r'([0-9]{3})-([0-9]{2})(?:\s*/[^/\s]+(?:/[^/\s]+)*)?')


def parse_linkage(value: str) -> tuple[str, str] | None:
    """Parse a MARC $6 identity, ignoring optional script/orientation suffixes."""
    match = re_linkage.fullmatch(value)
    return (match[1], match[2]) if match else None


class MarcException(Exception):
    # Base MARC exception class
    pass


class BadMARC(MarcException):
    pass


class NoTitle(MarcException):
    pass


class MarcBase:
    def linked_fields(self, original: str):
        """Yield valid 880 associations in record order, outside the field cache."""
        for tag, raw_field in self.read_fields(['880']):
            field = self.decode_field(raw_field)
            links = field.get_subfield_values(['6'])
            linkage = parse_linkage(links[0]) if links else None
            if linkage and linkage[0] == original:
                yield linkage[1], field

    def get_linkage(self, original: str, link: str):
        """Resolve a source $6 to its first reciprocal alternate-script field."""
        linkage = parse_linkage(link)
        if not linkage or linkage[0] != '880':
            return None
        for occurrence, field in self.linked_fields(original):
            if occurrence == linkage[1]:
                return field
        return None

    def read_isbn(self, f):
        found = []
        for k, v in f.get_subfields(['a', 'z']):
            m = re_isbn_and_price.match(v)
            if not m:
                m = re_isbn.match(v)
            if not m:
                continue
            found.append(m.group(1))
        return found

    def build_fields(self, want: list[str]) -> None:
        self.fields = {}
        want = set(want)
        for tag, line in self.read_fields(want):
            self.fields.setdefault(tag, []).append(line)

    def get_fields(self, tag: str) -> list:
        return [self.decode_field(f) for f in self.fields.get(tag, [])]
