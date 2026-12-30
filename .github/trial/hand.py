# independent recount from player_week + team_week of a run; never uses the build's own code
import pandas as pd,sys
D=sys.argv[1]+'/';R=lambda n:pd.read_csv(D+n+'.csv',low_memory=False)
tw,pw,pa,lw,ty=R('team_week'),R('player_week'),R('player_all_time'),R('league_week'),R('team_year')
f=tw[tw['Week Name']=='Final'];und=f[f['Win?'].isna()].Year.unique();print('undecided finals',und)
ch=f[~f.Year.isin(und)&(f['Win?'].astype(str)=='True')][['Team','Year']].drop_duplicates();print(ch.sort_values('Year').values.tolist())
p=pw.merge(ch);s=p[p['Starter/Bench']=='Starter'];fs=s.merge(f[['Team','Year','Week']])
exp={'Championships rostered by':p,'Championships started by':s,'Championships started in':fs}
for c,d in exp.items():
    n=d.drop_duplicates(['Player ID','Year']).groupby('Player ID').size();g=pa.set_index('Player ID')[c]
    print(c,'mismatches',int((g.fillna(0)!=n.reindex(g.index).fillna(0)).sum()),'of',len(g))
print(pa[pa.Player.isin(['Kirk Cousins','Travis Kelce'])][['Player']+list(exp)].to_string())
m=tw[tw.Margin>0].groupby(['Year','Week']).Margin.agg(['mean',lambda x:x.max()-x.min()]);l=lw.set_index(['Year','Week']);j=l.join(m)
print('avg margin off',int(((j['Avg margin']-j['mean']).abs()>.006).sum()),'range off',int(((j['Margin range']-j.iloc[:,-1]).abs()>.006).sum()),'of',len(j))
x=tw[(tw.Year==2026)&(tw.Week>=15)];print(x[['Team','Week','PF','Win?','Luck','Bottom half streak','Quiet streak','Loss from hardship?']].to_string())
w=tw['Win?'].astype(str)=='True';print('hardship losses on wins',int((w&(tw['Loss from hardship?'].astype(str)=='True')).sum()))
for a,b in(('Times Sisenzweig','Sisenzweig'),('Losses from hardship','Loss from hardship?')):
    n=tw.groupby(['Team','Year'])[b].apply(lambda q:(q.astype(str).isin(['True','1','1.0'])).sum());g=ty.set_index(['Team','Year'])[a];print(a,'off',int((g!=n).sum()))
