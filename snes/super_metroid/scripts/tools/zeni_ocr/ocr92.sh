#!/bin/bash
# $1 = idx, $2 = file
f=$2
t=$(convert "$f" -resize 200% -threshold 80% -negate png:- 2>/dev/null | tesseract - - --psm 7 2>/dev/null | tr -d '\n')
echo "$1|$t"
