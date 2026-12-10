# SOVET — Material Symbols Rounded

Официальные SVG из [Google Material Design Icons](https://github.com/google/material-design-icons), ревизия `10ecc14790612ca8fd164e3f4ffe9c16fc50d5b7`. Лицензия Apache 2.0 сохранена в templates/icons/LICENSE.txt. Изменены только атрибуты оформления и доступности SVG (class, aria-hidden, focusable, fill). Геометрия не изменена.

Используются локальные SVG, а не внешний шрифт: не требуется CDN, не ослабляется CSP, загружаются только нужные символы. Размер 20 px в Sidebar, 24 px в Tab Bar, 26 px в пустых состояниях. Цвет наследуется от текста. Активный пункт выделяется цветом и фоном. Это статические SVG стандартной толщины, поэтому оси FILL/WGHT и анимация заливки не подключены.

| Ключ макроса icon | Material Symbol |
|---|---|
| home | home |
| inbox | inbox |
| tasks | assignment |
| boards | view_kanban |
| more | more_horiz |
| members | group |
| settings | settings |
| chevron | chevron_right |
| add | add |

Новые иконки добавлять из официального набора, с сохранением лицензии, затем включать ключ в список макроса shell.html. Не смешивать с Font Awesome.
