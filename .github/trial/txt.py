import re,html,sys
s=open(sys.argv[1]).read();s=re.sub(r'<style.*?</style>','',s,flags=re.S);s=re.sub(r'</(p|li|div|h\d|tr|td)>','\n',s);s=html.unescape(re.sub(r'<[^>]+>','',s))
print('\n'.join(l.strip() for l in s.split('\n') if l.strip()))
