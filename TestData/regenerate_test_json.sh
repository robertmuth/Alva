#!/bin/bash
rm -f track_cache_test.json
python3 ../metadata_cache.py track_cache_test.json /music/Accappela/ 
sed -i -e "s|/music/Accappela||g"  track_cache_test.json
