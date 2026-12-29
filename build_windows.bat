@echo off
cd /d "%~dp0"
py -m pip install "PyMuPDF>=1.25.5" PySide6 pdf2docx openpyxl pyinstaller || goto :fail
py -m PyInstaller --noconfirm --onefile --windowed --name EditPDF edit_pdf.py || goto :fail
set "DIR=%LOCALAPPDATA%\EditPDF"
set "EXE=%DIR%\EditPDF.exe"
if not exist "%DIR%" mkdir "%DIR%"
copy /y "dist\EditPDF.exe" "%EXE%" || goto :fail
set "KEY=HKCU\Software\Classes\SystemFileAssociations\.pdf\shell\EditPDF"
reg add "%KEY%" /ve /d "Edit PDF" /f || goto :fail
reg add "%KEY%\command" /ve /d "\"%EXE%\" \"%%1\"" /f || goto :fail
echo Done. Installed to %EXE%
pause
exit /b 0
:fail
echo Build failed. See the messages above.
pause
exit /b 1
