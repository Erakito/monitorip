/* MonitorIP.exe : démarre le Python embarqué, sans console. */
#include <windows.h>
#include <stdio.h>
#include <wchar.h>

int WINAPI wWinMain(HINSTANCE h, HINSTANCE p, PWSTR args, int show) {
    static wchar_t dir[4096], cmd[16384];
    STARTUPINFOW si = {sizeof si};
    PROCESS_INFORMATION pi;
    DWORD n = GetModuleFileNameW(NULL, dir, 4096);
    wchar_t *slash = n && n < 4096 ? wcsrchr(dir, L'\\') : NULL;
    if (slash) {
        *slash = 0;
        _snwprintf(cmd, 16383, L"\"%ls\\python\\pythonw.exe\" -I \"%ls\\app\\desktop.py\"", dir, dir);
        if (CreateProcessW(NULL, cmd, NULL, NULL, FALSE, 0, NULL, dir, &si, &pi)) {
            AllowSetForegroundWindow(pi.dwProcessId);
            CloseHandle(pi.hThread);
            CloseHandle(pi.hProcess);
            return 0;
        }
    }
    MessageBoxW(NULL, L"Fichiers manquants : r\u00e9installez MonitorIP.", L"MonitorIP", MB_ICONERROR);
    return 1;
}
