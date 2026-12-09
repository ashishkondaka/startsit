#!/usr/bin/env bash
# Usage: bash ask.sh "<player card text>"
KEY=$(security find-generic-password -a "$USER" -s unsloth-decision-api -w)
MODEL=$(. ~/Projects/startsit/config.env; echo "$MODEL")
python3 -c '
import json,sys
q={"decision":{"type":"choice","instructions":"In a 12-team PPR league, should this player be in your starting lineup this week?","criteria":{"START":"likely to finish as a weekly starter at his position (top 12 QB/TE, top 24 RB/WR)","SIT":"likely to finish outside starter range, or not play"}},"tier":{"type":"score","instructions":"How will this player finish at his position this week?","criteria":["outside starter range or did not play","low-end starter","top-tier starter"]}}
print(json.dumps({"model":sys.argv[2],"state":sys.argv[1],"questions":q}))' "$1" "$MODEL" |
curl -s http://localhost:8888/v1/systemone -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" -d @- |
python3 -c 'import json,sys; a=json.load(sys.stdin)["answers"]; print("P(START) =", round(a["decision"]["probabilities"]["START"],3), "| tier =", round(a["tier"]["score"],2))'
