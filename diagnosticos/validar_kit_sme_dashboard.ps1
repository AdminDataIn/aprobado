# Only synthetic fixture. Never execute vendor macros, save the workbook or transmit.
param([Parameter(Mandatory)][string]$Kit, [Parameter(Mandatory)][string]$Destino)
$ErrorActionPreference='Stop'
$zip=(Resolve-Path -LiteralPath $Kit).Path
$dir=[IO.Path]::GetFullPath($Destino)
if ((Split-Path -Parent $zip) -ne (Split-Path -Parent $dir) -or (Test-Path -LiteralPath $dir)) {
    throw 'Use una subcarpeta nueva junto al kit privado.'
}
$orig='dd57903ab11cfedd628b7d188d2610b5e7632b70f5cdca4149421a285b761e09'
Add-Type -AssemblyName System.IO.Compression.FileSystem
$z=[IO.Compression.ZipFile]::OpenRead($zip)
try {
    [void][IO.Directory]::CreateDirectory($dir)
    foreach($key in @('Ensayo_SME_NO_REMITIR.xls','fixture.json','sme_ensayo_nativo.ps1')){
        $entry=$z.GetEntry($key)
        if(!$entry -or $entry.Length -gt 32MB){throw 'Kit incorrecto.'}
        [IO.Compression.ZipFileExtensions]::ExtractToFile($entry,(Join-Path $dir $key))
    }
} finally {$z.Dispose()}
$xls=Join-Path $dir 'Ensayo_SME_NO_REMITIR.xls'
$fixture=Join-Path $dir 'fixture.json'
$runner=Join-Path $dir 'sme_ensayo_nativo.ps1'
$gold=Join-Path $PSScriptRoot '../gestion_creditos/services/sme_ensayo_nativo.ps1'
$expected=([IO.File]::ReadAllText($gold)).Replace('DIGEST_FIXTURE',(Get-FileHash $fixture).Hash.ToLowerInvariant())
if ((Get-FileHash $xls).Hash -ine $orig -or
    $expected.Replace("`r`n","`n") -cne ([IO.File]::ReadAllText($runner)).Replace("`r`n","`n")) {throw 'Kit alterado.'}
$app=$null
$book=$null
try{
    $app=New-Object -ComObject Excel.Application
    if($app.Workbooks.Count -ne 0){throw 'Instancia ocupada.'}
    $app.AutomationSecurity=3
    $app.EnableEvents=$false
    $app.AskToUpdateLinks=$false
    $book=$app.Workbooks.Open($xls,0,$true)
    if(!$book.ReadOnly){throw 'Libro no abierto en lectura.'}
    & $runner -ExcelEnsayo $app
} finally {
    if($book){$book.Close($false)}
    if($app){$app.Quit()}
}
if((Get-FileHash $xls).Hash -ine $orig){throw 'Cambio de plantilla.'}
Write-Output 'PLANTILLA_ORIGINAL=INTACTA; XLS_GUARDADO=NO; VALIDACION_PROVEEDOR=NO_EJECUTADA'
