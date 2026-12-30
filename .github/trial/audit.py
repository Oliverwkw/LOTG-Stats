import pandas as pd,sys,os
A,B=sys.argv[1]+'/',sys.argv[2]+'/'
K={'player_week':['Player ID','Year','Week'],'team_week':['Team','Year','Week'],'league_week':['Year','Week'],'team_year':['Team','Year'],'player_year':['Player ID','Year'],'league_year':['Year'],'team_all_time':['Team'],'player_all_time':['Player ID']}
for f in sorted(x for x in os.listdir(A) if x.endswith('.csv')):
    a,b=[pd.read_csv(d+f,dtype=str,keep_default_na=False,low_memory=False) for d in(A,B)]
    n=f[:-4]
    if list(a.columns)!=list(b.columns): print(n,'COLUMNS',set(a)^set(b))
    if n in K:
        a,b=[d.drop_duplicates(K[n]).set_index(K[n]) for d in(a,b)]
        if len(a)!=len(b): print(n,'ROWS',len(a),len(b),list(a.index.symmetric_difference(b.index))[:5])
        i=a.index.intersection(b.index);a,b=a.loc[i],b.loc[i]
    elif a.shape!=b.shape: print(n,'SHAPE',a.shape,b.shape);continue
    c={k:int((a[k].values!=b[k].values).sum()) for k in a if k in b and (a[k].values!=b[k].values).any()}
    print(n,c or 'identical')
