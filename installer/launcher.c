/* PicSwift.exe - tiny GUI launcher.
 * Runs  <exe dir>\python\pythonw.exe -I "<exe dir>\app\PicSwift.pyw" <args>
 * -I (isolated mode): ignores PYTHONPATH/PYTHONHOME and user site-packages, so a
 * Python installed elsewhere on the PC can never interfere with the bundled one. */
#define WIN32_LEAN_AND_MEAN
#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#include <windows.h>
#include <wchar.h>

static const wchar_t *skip_argv0(const wchar_t *cmd) {
    if (*cmd == L'"') {
        cmd++;
        while (*cmd && *cmd != L'"') cmd++;
        if (*cmd == L'"') cmd++;
    } else {
        while (*cmd && *cmd != L' ' && *cmd != L'\t') cmd++;
    }
    while (*cmd == L' ' || *cmd == L'\t') cmd++;
    return cmd;
}

int WINAPI wWinMain(HINSTANCE h, HINSTANCE p, PWSTR cmdline, int show) {
    (void)h; (void)p; (void)cmdline; (void)show;
    wchar_t dir[MAX_PATH * 2];
    DWORD n = GetModuleFileNameW(NULL, dir, MAX_PATH * 2);
    if (n == 0 || n >= MAX_PATH * 2) return 1;
    wchar_t *slash = wcsrchr(dir, L'\\');
    if (slash) *slash = 0;

    wchar_t py[MAX_PATH * 2 + 64];
    swprintf(py, MAX_PATH * 2 + 64, L"%ls\\python\\pythonw.exe", dir);
    if (GetFileAttributesW(py) == INVALID_FILE_ATTRIBUTES) {
        MessageBoxW(NULL, L"PicSwift 구성 파일이 없습니다.\n프로그램을 다시 설치해 주세요.",
                    L"PicSwift", MB_ICONERROR);
        return 1;
    }
    const wchar_t *args = skip_argv0(GetCommandLineW());
    size_t len = wcslen(py) + wcslen(dir) + wcslen(args) + 128;
    wchar_t *cmd = (wchar_t *)HeapAlloc(GetProcessHeap(), 0, len * sizeof(wchar_t));
    if (!cmd) return 1;
    swprintf(cmd, len, L"\"%ls\" -I \"%ls\\app\\PicSwift.pyw\" %ls", py, dir, args);

    STARTUPINFOW si = { sizeof(si) };
    PROCESS_INFORMATION pi;
    if (!CreateProcessW(py, cmd, NULL, NULL, FALSE, 0, NULL, NULL, &si, &pi)) {
        MessageBoxW(NULL, L"PicSwift를 시작하지 못했습니다.", L"PicSwift", MB_ICONERROR);
        return 1;
    }
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return 0;
}
