#!/bin/bash
# $1 = idx, $2 = file
f=$2
t=$(convert "$f" -crop 860x60+200+0 +repage -resize 200% -threshold 80% -negate png:- 2>/dev/null | tesseract - - --psm 7 2>/dev/null | tr -d '\n')
echo "$1|$t"
