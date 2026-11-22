#!/bin/sh
# flag likely hallucinations / leaks in draft bodies; prints file:line:match only
cd "$(dirname "$0")"
P='living room|office|basement|coffee|wife|family|kids|colleague|my desk|midnight|3 ?a\.?m|2 ?a\.?m|keeps me up|specific kind of|in conclusion|unreleased|navi|embargo|<IP>|<ID>|<email>|<tunnel>|REDACTED|[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+|@|arijitroy\.com|\.env|password|I now |I have since|I monitor|refactor|94 ?GB|```|\*\*|TODO|\[|hallway|jet engine|whisper'
for f in ${@:-[0-9][0-9]-*.body.html}; do grep -noiE "$P" "$f" | sed "s|^|$f:|"; done
