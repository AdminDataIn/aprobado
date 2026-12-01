# Windows PowerShell on the isolated Excel workstation. Never opens another workbook.
param([object]$ExcelEnsayo)
$ErrorActionPreference = 'Stop'
$file = Join-Path $PSScriptRoot 'Ensayo_SME_NO_REMITIR.xls'
$fixture = Join-Path $PSScriptRoot 'fixture.json'
if ((Get-FileHash -LiteralPath $file).Hash -ine 'dd57903ab11cfedd628b7d188d2610b5e7632b70f5cdca4149421a285b761e09' -or
    (Get-FileHash -LiteralPath $fixture).Hash -ine 'DIGEST_FIXTURE') { throw 'Origen no acreditado.' }
$excel = if ($null -ne $ExcelEnsayo) { $ExcelEnsayo } else {
    [Runtime.InteropServices.Marshal]::GetActiveObject('Excel.Application')
}
$book = $excel.ActiveWorkbook
if (!$book -or $book.FullName -ine $file -or !$book.Saved -or $book.FileFormat -ne 56) {
    throw 'Abra la copia original del ensayo en Excel y dejela activa sin editar.'
}
$cells = $book.Worksheets.Item('Hoja1').Range('A5:AJ7')
if ($null -eq $cells.Locked -or $cells.Locked -or $null -eq $cells.HasFormula -or $cells.HasFormula -or
    $cells.NumberFormat -ne '@' -or $excel.WorksheetFunction.CountA($cells) -ne 0) {
    throw 'El destino no son las 108 celdas vacias acreditadas.'
}
$rows = Get-Content -LiteralPath $fixture -Raw -Encoding UTF8 | ConvertFrom-Json
if ($rows.Count -ne 3) { throw 'Fixture incorrecto.' }
$values = New-Object 'object[,]' 3,36
for ($i=0; $i -lt 3; $i++) {
    if ($rows[$i].Count -ne 36 -or $rows[$i][3] -cne 'PERSONA SINTETICA NO REMITIR') {throw 'Fixture incorrecto.'}
    for ($k=0; $k -lt 36; $k++) {
        $values[$i,$k]=[string]$rows[$i][$k]
    }
}
$cells.Value2 = $values
$read=$cells.Value2
for ($i=1; $i -le 3; $i++) { for ($k=1; $k -le 36; $k++) {
    if ($read[$i,$k] -cne $values[($i-1),($k-1)]) {throw 'No validar: lectura no coincidente.'}
} }
Write-Output '108/108 celdas cotejadas. Validacion y generacion pendientes en los controles nativos.'
