#!/usr/bin/env bash
# Assemble a Hugging Face Space repository for XI-Lab from this checkout.
#
#   deploy/hf-space/build_space.sh <output dir>
#
# <output dir> is either a new or empty folder, or a clone of the Space
# repository (git clone https://huggingface.co/spaces/<user>/<space>). In a
# clone, everything except .git is replaced. The script never commits, never
# pushes and reads no credentials. It prints the commands to push.
#
# It copies: the tracked source the image needs (backend/, ml/, agentic/,
# frontend/ without node_modules or dist, params.yaml, data/reference/), the
# trained artifacts the API reads (data/processed/{models,metrics,snapshots,
# predictions} and data/interim/<fmt>/<gender>/{lineups,matches}.parquet),
# deploy/hf-space/Dockerfile as Dockerfile, its .dockerignore, the Space
# README.md (with the front matter Hugging Face reads) and a .gitattributes
# that stores binaries and every file over 5 MB with Git LFS.
#
# Runs in bash on Linux, macOS and Git Bash on Windows. Needs git.
set -euo pipefail

LFS_MIN_BYTES=$((5 * 1024 * 1024))   # files at least this big go to LFS
HF_PLAIN_LIMIT=$((10 * 1024 * 1024)) # Hugging Face rejects non-LFS files over 10 MB
LFS_EXT='parquet lgb npy npz pkl joblib bin'

usage() {
  echo "Usage: $0 <output dir>" >&2
  exit 2
}

[ $# -eq 1 ] || usage
OUT_ARG=$1

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)
cd "$REPO"
git rev-parse --git-dir > /dev/null 2>&1 || { echo "error: $REPO is not a git checkout" >&2; exit 1; }

# --- The output folder ------------------------------------------------------
mkdir -p "$OUT_ARG"
OUT=$(cd "$OUT_ARG" && pwd)
case "$OUT/" in
  "$REPO/"*) echo "error: the output folder must be outside the repository ($REPO)" >&2; exit 1 ;;
esac
MARKER=.xilab-space-build
if [ -n "$(ls -A "$OUT")" ]; then
  if [ -d "$OUT/.git" ] || [ -f "$OUT/$MARKER" ]; then
    echo "Replacing the contents of $OUT (keeping .git)"
    find "$OUT" -mindepth 1 -maxdepth 1 ! -name .git -exec rm -rf {} +
  else
    echo "error: $OUT is not empty and is neither a git clone nor an earlier build" >&2
    exit 1
  fi
fi

copy() { # copy <path relative to the repo>
  mkdir -p "$OUT/$(dirname "$1")"
  cp "$REPO/$1" "$OUT/$1"
}

# --- Source (tracked files only, so nothing local or ignored leaks in) -------
n_src=0
while IFS= read -r -d '' f; do
  [ -f "$f" ] || continue # deleted in the working tree
  copy "$f"
  n_src=$((n_src + 1))
done < <(git ls-files -z -- backend ml agentic frontend params.yaml data/reference ':!:frontend/e2e')

# --- Trained artifacts (gitignored; must exist in this checkout) -----------
if [ ! -d data/processed/models ]; then
  echo "error: data/processed/models is missing. Copy the trained artifacts into data/ first" >&2
  echo "       (docs/DEPLOYMENT.md, \"Artifacts\")." >&2
  exit 1
fi
n_art=0
while IFS= read -r -d '' f; do
  copy "$f"
  n_art=$((n_art + 1))
done < <(
  for d in models metrics snapshots predictions; do
    if [ -d "data/processed/$d" ]; then
      find -L "data/processed/$d" -type f ! -name '*.tmp' -print0
    fi
  done
  if [ -d data/interim ]; then
    find -L data/interim -type f \( -name lineups.parquet -o -name matches.parquet \) -print0
  fi
)

# --- Space files --------------------------------------------------------------
cp "$HERE/Dockerfile" "$OUT/Dockerfile"
cp "$HERE/Dockerfile.dockerignore" "$OUT/.dockerignore"
cp "$HERE/README.md" "$OUT/README.md"
git rev-parse HEAD > "$OUT/$MARKER"

# --- .gitattributes: Git LFS for binaries and big files ------------------------
size_of() { wc -c < "$1" | tr -d ' '; }
lfs_ext() { # lfs_ext <path>: is the extension one stored in LFS by pattern?
  local e
  for e in $LFS_EXT; do
    case "$1" in *."$e") return 0 ;; esac
  done
  return 1
}
list_files() { (cd "$OUT" && find . -path ./.git -prune -o -type f -print) | sed 's|^\./||' | sort; }

{
  echo "# Written by deploy/hf-space/build_space.sh: Git LFS for binaries and files over 5 MB."
  for e in $LFS_EXT; do echo "*.$e filter=lfs diff=lfs merge=lfs -text"; done
  list_files | while IFS= read -r f; do
    lfs_ext "$f" && continue
    if [ "$(size_of "$OUT/$f")" -ge "$LFS_MIN_BYTES" ]; then
      echo "/$(printf '%s' "$f" | sed 's/ /[[:space:]]/g') filter=lfs diff=lfs merge=lfs -text"
    fi
  done
} > "$OUT/.gitattributes"

# --- Report -------------------------------------------------------------------
is_lfs() {
  lfs_ext "$1" || grep -qxF "/$1 filter=lfs diff=lfs merge=lfs -text" "$OUT/.gitattributes"
}
mb() { awk -v b="$1" 'BEGIN { printf "%.1f MB", b / 1048576 }'; }
total=0 lfs_total=0 lfs_n=0 n_all=0 bad=0
while IFS= read -r f; do
  s=$(size_of "$OUT/$f")
  total=$((total + s)); n_all=$((n_all + 1))
  if is_lfs "$f"; then
    lfs_total=$((lfs_total + s)); lfs_n=$((lfs_n + 1))
  elif [ "$s" -gt "$HF_PLAIN_LIMIT" ]; then
    echo "error: $f is $s bytes, over the 10 MB limit for files outside Git LFS" >&2
    bad=1
  fi
done < <(list_files)

echo
echo "Space repository assembled in: $OUT"
echo "  files:           $n_all ($n_src tracked source files from $(git rev-parse --short HEAD), $n_art artifact files)"
echo "  total size:      $(mb "$total") ($total bytes)"
echo "  Git LFS:         $(mb "$lfs_total") in $lfs_n files"
echo "  largest files:"
list_files | while IFS= read -r f; do echo "$(size_of "$OUT/$f") $f"; done | sort -rn | head -6 |
  while read -r s f; do
    if is_lfs "$f"; then tag=LFS; else tag=git; fi
    echo "    $(mb "$s")  [$tag]  $f"
  done
[ "$bad" -eq 0 ] || exit 1

cat <<EOF

Nothing was committed or pushed. To deploy (needs git and git-lfs, and a
Docker Space created on huggingface.co with the blank template):

  hf auth login --add-to-git-credential   # once; paste a write token when asked
  cd "$OUT"
EOF
if [ ! -d "$OUT/.git" ]; then
  cat <<'EOF'
  git init -b main
  git remote add origin https://huggingface.co/spaces/<user>/<space>
  git fetch origin && git reset --soft origin/main   # build on the Space's first commit
EOF
fi
cat <<'EOF'
  git lfs install
  git add -A
  git commit -m "Deploy XI-Lab"
  git push origin main

Then watch the build in the Space's Logs tab, and check
https://<user>-<space>.hf.space/api/ready and /agent-manifest.json.
EOF
