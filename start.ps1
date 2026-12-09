[CmdletBinding()]
param(
    [switch]$NoBrowser,
    [switch]$Skip1C,
    [switch]$Open1C
)

$ErrorActionPreference = 'Stop'
if ($Skip1C -and $Open1C) {
    throw 'Используйте только один из параметров -Skip1C и -Open1C.'
}

function Find-1CPlatform {
    $roots = @($env:ProgramFiles, ${env:ProgramFiles(x86)})
    $installations = foreach ($root in ($roots | Where-Object { $_ } | Select-Object -Unique)) {
        Get-ChildItem -LiteralPath (Join-Path $root '1cv8') -Directory -ErrorAction SilentlyContinue |
            Where-Object { $_.Name -match '^\d+\.\d+\.\d+\.\d+$' } |
            ForEach-Object {
                $executable = Join-Path $_.FullName 'bin\1cv8.exe'
                if (([version]$_.Name -ge [version]'8.5.1.0') -and (Test-Path -LiteralPath $executable -PathType Leaf)) {
                    [pscustomobject]@{ Version = [version]$_.Name; Executable = $executable }
                }
            }
    }
    $installations | Sort-Object Version -Descending | Select-Object -First 1 -ExpandProperty Executable
}

function Initialize-1CBase {
    param([string]$Platform)

    $localDir = Join-Path $PSScriptRoot '.gis-local'
    $base = Join-Path $localDir '1C'
    if (Test-Path -LiteralPath (Join-Path $base '1Cv8.1CD') -PathType Leaf) {
        return $base
    }
    if (Test-Path -LiteralPath $base) {
        throw "В каталоге $base отсутствует файл 1Cv8.1CD."
    }

    $configuration = Join-Path $PSScriptRoot 'oneC\ГИС.cf'
    if (-not (Test-Path -LiteralPath $configuration -PathType Leaf)) {
        throw "Файл конфигурации отсутствует: $configuration"
    }

    New-Item -ItemType Directory -Path $localDir -Force | Out-Null
    $staging = Join-Path $localDir ('setup-' + [guid]::NewGuid().ToString('N'))
    $log = "$staging.log"
    Write-Host 'Создаю учебную базу 1С…'
    $arguments = 'CREATEINFOBASE File="{0}"; /UseTemplate "{1}" /DisableStartupDialogs /DisableStartupMessages /Out "{2}"' -f $staging, $configuration, $log
    $process = Start-Process -FilePath $Platform -ArgumentList $arguments -WindowStyle Hidden -PassThru
    if (-not $process.WaitForExit(120000)) {
        Stop-Process -InputObject $process -ErrorAction SilentlyContinue
        throw "1С не завершила создание базы за две минуты. Журнал: $log"
    }
    if ($process.ExitCode -ne 0 -or -not (Test-Path -LiteralPath (Join-Path $staging '1Cv8.1CD') -PathType Leaf)) {
        throw "1С не создала базу из шаблона. Журнал: $log"
    }
    Rename-Item -LiteralPath $staging -NewName '1C'
    return $base
}

Push-Location -LiteralPath $PSScriptRoot
try {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        throw 'Установите Docker Desktop и запустите его в режиме Linux containers.'
    }
    docker compose version | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Docker Compose недоступен.' }
    $engine = docker info --format '{{.OSType}}'
    if ($LASTEXITCODE -ne 0) { throw 'Запустите Docker Desktop и повторите команду.' }
    if ($engine -ne 'linux') { throw 'Переключите Docker Desktop в режим Linux containers.' }

    if (-not (Test-Path -LiteralPath '.env' -PathType Leaf)) {
        $password = 'Gis!' + [guid]::NewGuid().ToString('N')
        $flaskSecret = [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')
        @("MSSQL_SA_PASSWORD=$password", "FLASK_SECRET_KEY=$flaskSecret") |
            Set-Content -LiteralPath '.env' -Encoding ASCII
        Write-Host 'Создан .env с паролем SQL Server и секретным ключом Flask.'
    }

    docker compose up -d --build
    if ($LASTEXITCODE -ne 0) { throw 'Docker Compose не смог запустить проект. Подробности выведены выше.' }

    $mapping = docker compose port app 5000
    if ($LASTEXITCODE -ne 0 -or $mapping -notmatch ':(\d+)$') {
        throw 'Не удалось определить порт веб-приложения.'
    }
    $url = "http://localhost:$($Matches[1])"
    $deadline = (Get-Date).AddMinutes(2)
    $ready = $false
    do {
        try {
            $response = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 3
            $ready = $response.StatusCode -eq 200
        }
        catch {
            if (docker compose ps -a --status exited -q app) { break }
            Start-Sleep -Seconds 2
        }
    } until ($ready -or (Get-Date) -ge $deadline)

    if (-not $ready) {
        docker compose logs --tail 40 app db
        throw "Приложение не ответило по адресу $url."
    }
    Write-Host "Веб-приложение: $url"
    if (-not $NoBrowser) { Start-Process $url }

    if (-not $Skip1C) {
        $platform = Find-1CPlatform
        if ($platform) {
            $base = Initialize-1CBase -Platform $platform
            Write-Host "Учебная база 1С: $base"
            if ($Open1C) {
                Start-Process -FilePath $platform -ArgumentList ('ENTERPRISE /F "{0}"' -f $base)
            }
        }
        elseif ($Open1C) {
            throw 'Платформа 1С:Предприятие 8.5.1 или новее не найдена в Program Files.'
        }
        else {
            Write-Host 'Шаг 1С пропущен. Для него нужна установленная платформа 1С:Предприятие 8.5.1 или новее.'
        }
    }
}
finally {
    Pop-Location
}
