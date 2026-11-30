' Restart agent v3 without windows or UAC prompt (via scheduled task)
CreateObject("WScript.Shell").Run "schtasks /run /tn ""GameLauncher v3 RESTART""", 0, False
