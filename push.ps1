# push.ps1 - put this working tree on GitHub, from this machine.
#
# Run it with push.cmd (which bypasses the script execution policy):
#
#     push.cmd
#
# It clones the repository into a temporary folder, copies this working tree
# over the clone, commits the code first and the repository files second, then
# pushes. It never force-pushes and it never rewrites history.
#
# The URL lives here, in a file, so nothing has to be typed into a terminal:
# the ":" character cannot be typed over a remote desktop session, because it
# arrives as Enter.

$ErrorActionPreference = 'Stop'

$repo = 'https://github.com/Developer-Parth/handglide'
# Push the folder this script sits in. It used to be a hardcoded path, and
# running it from somewhere else published the wrong tree once.
$work = $PSScriptRoot
$temp = Join-Path $env:TEMP 'handglide-push'

$identityName = 'Parth Thukral'
$identityEmail = 'parththukral876@gmail.com'

function Say($text) { Write-Host "== $text" }

if (-not (Test-Path (Join-Path $work 'handglide'))) {
    throw "This does not look like the handglide folder: $work"
}

Say "pushing $work"
Say "clone $repo"
if (Test-Path $temp) { Remove-Item $temp -Recurse -Force }
git clone $repo $temp
if ($LASTEXITCODE -ne 0) { throw "git clone failed (exit $LASTEXITCODE)" }

Say 'set the commit identity for this repository only'
git -C $temp config user.name $identityName
git -C $temp config user.email $identityEmail

Say 'copy the working tree over the clone'
# /E includes subfolders, /XD skips the clone's own .git and any caches.
$null = robocopy $work $temp /E /XD .git __pycache__ .pytest_cache /XF push.ps1 push.cmd *.pyc /NFL /NDL /NJH /NJS
if ($LASTEXITCODE -ge 8) { throw "robocopy failed (exit $LASTEXITCODE)" }

Set-Location $temp

Say 'commit 1: the code'
git add handglide tests docs examples pyproject.toml .gitignore QUICKSTART.md run.cmd
git commit -m 'handglide: capture, actions, UI Automation, verification and the loop'
if ($LASTEXITCODE -ne 0) { Write-Host 'nothing to commit in the code step (already up to date)' }

Say 'commit 2: README, licence and brand assets'
if (Test-Path 'README.md') { git add README.md }
if (Test-Path 'LICENSE') { git add LICENSE }
if (Test-Path 'assets') {
    git add assets
    # .gitignore ignores *.png, so the social preview needs to be forced in.
    if (Test-Path 'assets/social-preview.png') { git add -f assets/social-preview.png }
}
git commit -m 'Add the README, the MIT licence and the project artwork'
if ($LASTEXITCODE -ne 0) { Write-Host 'nothing to commit in the documentation step (already up to date)' }

Say 'push'
$branch = (git rev-parse --abbrev-ref HEAD).Trim()
if ($branch -eq 'HEAD' -or [string]::IsNullOrWhiteSpace($branch)) {
    git branch -M main
    $branch = 'main'
}
git push -u origin $branch
if ($LASTEXITCODE -ne 0) {
    throw "git push failed (exit $LASTEXITCODE). If it asked for a password or a token, stop here and report it: do not create a token."
}

Say 'done'
git log --oneline -5
Write-Host ''
Write-Host "repository: https://github.com/Developer-Parth/handglide"
Write-Host "branch:     $branch"
