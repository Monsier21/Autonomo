#Requires AutoHotkey v2.0
#SingleInstance Force
; Подсветка кликов и свайпов для записи экрана.
;   клик левой - красный круг, правой - синий;
;   свайп (зажал левую и повёл) - жёлтый след по пути, зелёный круг там, где отпустил.
; Запуск: правой кнопкой по файлу -> "Запуск от имени администратора" (чтобы работало поверх игр).
; Выход: Ctrl+Alt+F8 (или иконка AHK в трее -> Exit).
CoordMode "Mouse", "Screen"
global SIZE := 44, DOT := 14
global sx := 0, sy := 0, lx := 0, ly := 0, moved := false

~LButton:: {
    global sx, sy, lx, ly, moved
    MouseGetPos &sx, &sy
    lx := sx, ly := sy, moved := false
    Mark(sx, sy, SIZE, "FF2020", 500)
    SetTimer(Trail, 25)
}
~LButton Up:: {
    global moved
    SetTimer(Trail, 0)
    if moved {
        MouseGetPos &x, &y
        Mark(x, y, SIZE, "20D040", 900)
    }
}
~RButton:: {
    MouseGetPos &x, &y
    Mark(x, y, SIZE, "2080FF", 500)
}
^!F8::ExitApp

Trail() {
    global lx, ly, moved, sx, sy
    MouseGetPos &x, &y
    if (Abs(x - lx) + Abs(y - ly) < 10)
        return
    lx := x, ly := y
    if (Abs(x - sx) + Abs(y - sy) > 20)
        moved := true
    Mark(x, y, DOT, "FFD020", 900)
}

Mark(x, y, s, color, ms) {
    g := Gui("+AlwaysOnTop -Caption +ToolWindow -DPIScale +E0x20")   ; E0x20 - клики проходят насквозь
    g.BackColor := color
    g.Show("NA x" (x - s // 2) " y" (y - s // 2) " w" s " h" s)
    WinSetRegion("0-0 W" s " H" s " E", g)
    WinSetTransparent(150, g)
    SetTimer(() => g.Destroy(), -ms)
}
