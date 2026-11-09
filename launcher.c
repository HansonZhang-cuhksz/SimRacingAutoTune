#include <windows.h>
#include <shellapi.h>

/*
 * SimRacingAutoTune (ACAutoTune) Windows Launcher Executable
 *
 * Provides a native Windows .exe entry point that launches the local GUI
 * via ACAutoTune.bat, ensuring full compatibility with Windows environment
 * loading, Conda paths, and Python runtimes.
 */
int WINAPI WinMain(HINSTANCE hInst, HINSTANCE hPrev, LPSTR lpCmdLine, int nShow) {
    char dir[MAX_PATH];
    GetModuleFileNameA(NULL, dir, MAX_PATH);
    char *last = strrchr(dir, '\\');
    if (last) {
        *last = '\0';
    }

    ShellExecuteA(NULL, "open", "ACAutoTune.bat", lpCmdLine, dir, SW_SHOW);
    return 0;
}
