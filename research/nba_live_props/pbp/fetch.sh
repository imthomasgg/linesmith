#!/bin/sh
# Download the ESPN-derived 2026-27 NBA files (sportsdataverse / hoopR) into an otherwise empty directory.
# usage: sh fetch.sh /home/user/work/lp/pbp_raw/sdv
set -e
D="$1"; mkdir -p "$D"
B=https://github.com/sportsdataverse/sportsdataverse-data/releases/download
curl -fsSL -m 600 -o "$D/play_by_play_2027.parquet" "$B/espn_nba_pbp/play_by_play_2027.parquet"
curl -fsSL -m 600 -o "$D/player_box_2027.parquet"   "$B/espn_nba_player_boxscores/player_box_2027.parquet"
curl -fsSL -m 600 -o "$D/nba_schedule_2027.parquet" "$B/espn_nba_schedules/nba_schedule_2027.parquet"
# then:  cd /tmp && python3 -I /home/user/work/lp/pbp_scripts/build.py "$D" /home/user/work/lp/pbp 2026-11-08 2026-12-16
#        cd /tmp && python3 -I /home/user/work/lp/pbp_scripts/validate.py /home/user/work/lp/pbp "$D"
# Per-game raw ESPN JSON (same wallclock values) is also at
#   https://raw.githubusercontent.com/sportsdataverse/hoopR-nba-raw/main/nba/json/raw/<game_id>.json
