import sys, xml.etree.ElementTree as ET, json
ns={'a':'http://www.w3.org/2005/Atom','x':'http://arxiv.org/schemas/atom'}
t=ET.parse(sys.argv[1]); out={}
for e in t.getroot().findall('a:entry',ns):
    i=e.find('a:id',ns).text.split('/abs/')[-1]
    d=dict(id=i,title=' '.join(e.find('a:title',ns).text.split()),
      authors=[a.find('a:name',ns).text for a in e.findall('a:author',ns)],
      published=e.find('a:published',ns).text[:10], updated=e.find('a:updated',ns).text[:10])
    c=e.find('x:comment',ns); d['comment']=' '.join(c.text.split()) if c is not None else ''
    j=e.find('x:journal_ref',ns); d['journal_ref']=j.text if j is not None else ''
    dd=e.find('x:doi',ns); d['doi']=dd.text if dd is not None else ''
    out[i.split('v')[0]]=d
    print(f"{i} | {d['published']} | n={len(d['authors'])} | {d['title']}\n   A: {'; '.join(d['authors'])}\n   C: {d['comment']} | J: {d['journal_ref']} | DOI: {d['doi']}")
json.dump(out,open(sys.argv[2],'w'),ensure_ascii=False,indent=1)
