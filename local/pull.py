import nflreadpy as nfl, polars as pl
S=list(range(2019,2027))
out={}
out['stats']=nfl.load_player_stats(S)
out['snaps']=nfl.load_snap_counts(S)
out['inj']=nfl.load_injuries(S[:-1]) 
try:
    out['inj']=pl.concat([out['inj'],nfl.load_injuries(2026)],how='diagonal_relaxed')
except Exception as e: print('inj2026 fail',e)
out['sched']=nfl.load_schedules(S)
out['ros']=nfl.load_rosters_weekly(S)
out['players']=nfl.load_players()
out['ffopp']=nfl.load_ff_opportunity(S)
out['pbp']=nfl.load_pbp(S).select(['season','week','season_type','posteam','yardline_100','play_type','rusher_player_id','receiver_player_id','passer_player_id','two_point_attempt'])
for k,v in out.items():
    v.write_parquet(f'raw_{k}.parquet'); print(k,v.shape)
