# pinref

Скачивает Pinterest-пины и делает раскадровку для AI-агентов.

Поддерживает обычные ссылки `pinterest.com/pin/<id>` и короткие `pin.it/...`
(шаринг из мобильного приложения). В `info.md` попадают og:title и описание
пина — готовый контекст для дизайн-агента.

## Установка зависимостей

```bash
brew install yt-dlp ffmpeg
```

## Примеры

```bash
# Файл со ссылками (по одной на строку, # — комментарии)
./pinref.py refs.txt

# URL прямо в аргументах
./pinref.py "https://www.pinterest.com/pin/424605071112831904/"

# Несколько URL + своя выходная папка
./pinref.py "https://www.pinterest.com/pin/123/" "https://www.pinterest.com/pin/456/" -o ~/Desktop/my-refs
```

## Структура вывода

```
refs/
  01-424605071112831904/
    source.mp4          ← исходное видео
    frames/
      frame_000.png
      frame_001.png
      ...
    contact-sheet.jpg   ← все кадры одной сеткой (для AI-агента)
    info.md             ← метаданные, og:title, описание пина + место для заметок
  02-987654321/
    image.jpg           ← для картиночного пина
    info.md
```
