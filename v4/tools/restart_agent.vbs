' Restart agent v4 without windows or UAC prompt (via scheduled task)
CreateObject("WScript.Shell").Run "schtasks /run /tn ""GameLauncher v4 RESTART""", 0, False
