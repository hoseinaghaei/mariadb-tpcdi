#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
output_dir="${1:-build}"
mkdir -p -- "$output_dir"
latexmk -xelatex -interaction=nonstopmode -halt-on-error -outdir="$output_dir" main.tex
