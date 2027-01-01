# Direction

## Three storylines

**1. The same floor, from first frame to last (recommended).** *Device:* one paper floor of hats is built, sorted into groups and finally tested. *Form:* the floor never leaves; each chapter does one thing to it. *First 2 seconds:* a hat lies on the table and a second one slides in and locks against it. *Last shot:* a tracing of the floor slides across it and misses, for good. *Bold choice:* no title card, and no scene that is only text.

**2. The repeat on trial.** *Device:* "a repeat" is the suspect, and each chapter removes one place it could hide. *Form:* a case board with sketches pinned to it. *First 2 seconds:* two photos of floors, one stamped REPEATS. *Last shot:* the board with every hiding place crossed out.

**3. Sixty years of fewer tiles.** *Device:* a countdown, 20,426 tiles to 2 to 1. *Form:* a counter over a shrinking pile of tiles. *First 2 seconds:* a heap of thousands of squares. *Last shot:* one hat alone.

Recommended: 1, because the reason the hats never repeat is in the groups of that very floor, so nothing has to be introduced twice.

## Look

- **Medium:** cut paper on a light table. Ground `#F4EEE1`, paper grain; ink `#23262B`, muted `#5C574C`; calm style.
- **Fixed colours:** four tints for the four kinds of group; one brown, darker to lighter, for a small, a bigger and a giant group; mirrored hats dark blue; a slide red. Red appears only for a slide or for the step that breaks it.
- **Type:** titles 44 pt, body 30, labels 24.
- **No realistic 3D footage.** Everything is flat, so it is all Manim and renders in minutes.

## Motion

Enter 0.8 s, move 1.0 s, exit 0.4 s. At most three separate things move at once; a whole floor counts as one.

## Opening and ending

- **Opening:** frame 0 is a hat on the table, large. Copies arrive one at a time, then faster, until the frame is full. The title arrives as type over the floor.
- **Ending:** the same floor. A red tracing of one patch lifts, slides, and misses in place after place. The answer is written beside it.

## Seams

1. Opening to 1: the camera pulls back from the hats to a plain hexagon floor beside them (compare).
2. 1 to 2: the hexagon floor clears tile by tile and leaves one gap, hat-shaped.
3. 2 to 3: zoom out from one hat to its cluster.
4. 3 to 4: the one giant group fades and the whole floor comes back, with a red arrow on it.
5. 4 to the ending: the arrow breaks, and the opening floor is there again.

Chapter titles arrive with `words_in`, `slot`, `blur_in`, `letters_in` and `accent_word`, no two in a row the same.

## BANNED

The same title card; a faded "01"; everything fading up; a Recap bullet slide; three cards in a row; icons in circles; a still end card; a heading on every scene; narration that reads the screen; small things floating in the middle; glow for decoration; a floor drawn from memory (every hat comes from `tools/hats.py`); showing the skipped step as if it were proved.
