"""Read-only cross-source chemical identity reconciliation.

Names and formulas are never identity evidence. An incomplete record can be
enriched only through explicit external identifiers with one unambiguous full
InChIKey. All source records remain unchanged in the scientific database.
"""
import re

def identifier(database,accession):
    database=str(database).strip().lower();value=str(accession).strip()
    if database in ('kegg','kegg compound'):
        value=re.sub(r'^(?:kegg:|cpd:)','',value,flags=re.I).upper()
        return ('kegg',value) if re.fullmatch(r'C\d{5}',value) else None
    if database in ('chebi','pubchem','pubchem compound'):
        kind='chebi' if database=='chebi' else 'pubchem'
        value=re.sub(r'^(?:chebi:|pubchem:|cid\s*)','',value,flags=re.I)
        return (kind,value) if value.isdigit() else None
    return None

def resolve(values,query):
    values=[{**value} for value in values];evidence={};enriched=[]
    cached={}
    def lookup(sql,args):
        key=(sql,tuple(args))
        if key not in cached:cached[key]=query(sql,args)
        return cached[key]
    for value in values:
        original={**value}
        links=lookup('SELECT db_name,accession FROM compound_xrefs WHERE compound_id=?',(value['id'],))
        keys={key for row in links if (key:=identifier(row['db_name'],row['accession']))}
        prefix,_,accession=value['id'].partition(':');own=identifier(prefix,accession)
        if own:keys.add(own)
        candidates=[]
        for kind,accession in sorted(keys):
            variants=[accession,kind+':'+accession]
            if kind=='chebi':variants.append('CHEBI:'+accession)
            marks=','.join('?' for _ in variants)
            databases={'kegg':['KEGG','kegg','kegg compound','KEGG COMPOUND'],'chebi':['ChEBI','CHEBI','chebi'],'pubchem':['PUBCHEM','PubChem','pubchem','pubchem compound']}[kind]
            dbmarks=','.join('?' for _ in databases)
            candidates.extend(lookup('SELECT c.id,c.name,c.formula,c.smiles,c.inchi_key,c.source_url FROM compound_xrefs x JOIN compounds c ON c.id=x.compound_id WHERE x.db_name IN ('+dbmarks+') AND x.accession IN ('+marks+') AND c.inchi_key IS NOT NULL LIMIT 80',
              (*databases,*variants)))
            candidates.extend(lookup('SELECT id,name,formula,smiles,inchi_key,source_url FROM compounds WHERE id=? AND inchi_key IS NOT NULL',(kind+':'+accession,)))
        full_keys={row['inchi_key'] for row in candidates if row.get('inchi_key')}
        known=value.get('inchi_key')
        if known:matching=[row for row in candidates if row.get('inchi_key')==known]
        elif len(full_keys)==1:known=next(iter(full_keys));value['inchi_key']=known;matching=[row for row in candidates if row.get('inchi_key')==known]
        else:matching=[]
        if matching:
            donor=max(matching,key=lambda row:(bool(row.get('smiles')),bool(row.get('formula'))))
            if not original.get('smiles') and donor.get('smiles'):
                # The chosen primary ID must itself contain usable structure
                # data when an existing study service reloads that source row.
                value['id']=donor['id'];value['source_url']=donor.get('source_url')
            for field in ('smiles','formula'):
                if not value.get(field) and donor.get(field):value[field]=donor[field]
            value['identity_basis']='explicit_cross_reference_and_full_inchikey'
            value['identity_source_id']=donor['id']
        evidence[value['id']]=evidence.get(value['id'],[])+[original]+matching
        enriched.append(value)
    def _primary_rank(row):
        rid = str(row.get('id') or '')
        pref = 3 if rid.startswith('kegg:') else (2 if rid.startswith('pubchem:') else (1 if rid.startswith('biocyc:PLANT:') else 0))
        return (
            1 if row.get('inchi_key') else 0,
            1 if row.get('smiles') else 0,
            1 if row.get('formula') else 0,
            pref,
        )

    def _compat_formula(a, b):
        fa = (a or '').strip().upper()
        fb = (b or '').strip().upper()
        return (not fa) or (not fb) or (fa == fb)

    # Sort richest / InChIKey-verified records first so sparse records attach cleanly to them
    ordered = sorted(enriched, key=_primary_rank, reverse=True)
    groups = {}

    def _attach(group, value):
        for field in ('smiles', 'formula', 'inchi_key'):
            if not group.get(field) and value.get(field):
                group[field] = value[field]
        linked = [value] + evidence.get(value['id'], [])
        for row in linked:
            if all(source['id'] != row['id'] for source in group['sources']):
                group['sources'].append({field: row.get(field) for field in ('id', 'name', 'source_url')})

    # Pass 1: records with explicit InChIKey (strictly never merge different known InChIKeys)
    unkeyed = []
    for value in ordered:
        if value.get('inchi_key'):
            key = ('inchi', value['inchi_key'])
            group = groups.setdefault(key, {**value, 'sources': []})
            _attach(group, value)
        else:
            unkeyed.append(value)

    # Pass 2: sparse/unkeyed records (e.g. chebi stub lacking xref/inchi_key)
    for value in unkeyed:
        smi = (value.get('smiles') or '').strip()
        nm = (value.get('name') or '').strip().lower()
        target_group = None
        if smi:
            smi_matches = [g for g in groups.values() if (g.get('smiles') or '').strip() == smi and _compat_formula(g.get('formula'), value.get('formula'))]
            if len(smi_matches) == 1:
                target_group = smi_matches[0]
        if target_group is None and nm:
            nm_matches = [g for g in groups.values() if (g.get('name') or '').strip().lower() == nm and _compat_formula(g.get('formula'), value.get('formula'))]
            if len(nm_matches) == 1:
                target_group = nm_matches[0]
        if target_group is not None:
            _attach(target_group, value)
        else:
            key = ('smi', smi) if smi else (('name', nm, (value.get('formula') or '').strip().upper()) if nm else ('id', value['id']))
            group = groups.setdefault(key, {**value, 'sources': []})
            _attach(group, value)

    return list(groups.values())
