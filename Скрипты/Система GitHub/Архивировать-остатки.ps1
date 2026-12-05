# Preserve residual local data of explicitly retired tools after Git updates.
param([Parameter(Mandatory=$true)][string]$RepoRoot,
      [Parameter(Mandatory=$true)][string]$GitExe)
$ErrorActionPreference = 'Stop'
$tools = Join-Path $RepoRoot 'Скрипты\Пение\Добавление минуса в репертуар\Инструменты репертуара'
$archive = Join-Path $tools '# Архив'
$names = @('Исправление лирики','Распределение минусов','Синхронизация версий минусов','Подготовка текстов')
foreach ($name in $names) {
    $source = Join-Path $tools $name
    if (-not (Test-Path -LiteralPath $source -PathType Container)) { continue }
    $relative = $source.Substring($RepoRoot.Length).TrimStart('\').Replace('\','/')
    # Never retire anything still tracked by HEAD or the index.
    $tracked = @(& $GitExe -C $RepoRoot ls-files -- "$relative/")
    if ($LASTEXITCODE -ne 0) { throw "Cannot inspect tracked paths: $relative" }
    if ($tracked.Count) { continue }
    $dest = Join-Path $archive $name
    if (-not (Test-Path -LiteralPath $archive -PathType Container)) { throw "Archive missing: $archive" }
    foreach ($ancestor in @($tools,$archive,$source,$dest)) {
        if (Test-Path -LiteralPath $ancestor) {
            $item = Get-Item -LiteralPath $ancestor -Force
            if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Reparse point: $ancestor" }
        }
    }
    # Move the whole residual tree, never follow links or overwrite existing data.
    # The maintenance migration recognizes archive/<tool>/data.
    if (-not (Test-Path -LiteralPath $dest)) {
        Move-Item -LiteralPath $source -Destination $dest -ErrorAction Stop
        Write-Host "Archived local remainder: $relative"
        continue
    }
    $children = @(Get-ChildItem -LiteralPath $source -Force)
    $collisions = @($children | Where-Object { Test-Path -LiteralPath (Join-Path $dest $_.Name) })
    if ($collisions.Count) {
        Write-Warning "Local archive collision; preserving original folder: $relative"
        continue
    }
    foreach ($child in $children) {
        Move-Item -LiteralPath $child.FullName -Destination (Join-Path $dest $child.Name) -ErrorAction Stop
    }
    # Nonrecursive: if another process created a file, keep it rather than delete.
    [IO.Directory]::Delete($source, $false)
    Write-Host "Archived local remainder: $relative"
}
