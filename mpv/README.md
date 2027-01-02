# MPV installation

```shell
# windows powershell as admin
winget install -e --id shinchiro.mpv --silent
winget upgrade shinchiro.mpv 

# reopen shell

# allow local/remote PowerShell scripts
Set-ExecutionPolicy RemoteSigned -Scope CurrentUser

# uosc installer "vanilla"
# https://github.com/tomasklaen/uosc
irm https://raw.githubusercontent.com/tomasklaen/uosc/HEAD/installers/windows.ps1 | iex


# disable mpv built in - enable uosc
@"
osc=no
osd-bar=no
border=no
"@ | Set-Content -Path "$env:APPDATA\mpv\mpv.conf" -Encoding ASCII
```


* Add  .lua scripts into %APPDATA%\mpv\scripts\ 
* Bind them in %APPDATA%\mpv\input.conf.
* Update uosc: right-click menu - Utils → Update uosc

* Entire setup in %APPDATA%\mpv\.  
   Copying to ~/.config/mpv/ on Linux or macOS 



## Old - 2026

* https://mpv.io/
    * Install to C:\Program Files\mpv\

* https://github.com/stax76/mpv-hero
    * mpv.net - maintainer Frank Skare died 2026 - use Vanilla mpv now
    * overwrite contents to mpv dir above
    * everything now in `portable_config`
            * app dir - script-*     can be removed
            * app dir - input.conf   can be removed
            * app dir - *.bat files  can be removed

    * Run C:\Program Files\mpv\installer\mpv-install.bat


* add to C:\Program Files\mpv\portable_config\scripts\
    encode.lua
    crop.lua

## save screenshot
s


## encode cropped area (press once to mark START, press ENTER to mark END)
e     script-message-to encode set-timestamp
ENTER script-message-to encode set-timestamp


## crop (occivink)
c     script-message-to crop start-crop

