# Hebrew Doctor

שרת MCP שמאפשר ל-Claude לתקן בעיות נפוצות בעבודה בעברית על המחשב: קבצים שנפתחים בג'יבריש, טקסט שהוקלד בשפת מקלדת לא נכונה, עברית הפוכה שהועתקה מ-PDF ושמות קבצים שנשברו אחרי חילוץ ZIP.

הבעיות שהוא מתקן:

| הבעיה | איך היא נראית | הכלי שמתקן |
|---|---|---|
| קובץ בקידוד ישן (Windows-1255) או שנשמר בטעות בקידוד שגוי | `ùìåí òåìí` או `×©×œ×•×` | `fix_encoding` |
| טקסט שהוקלד כשהמקלדת הייתה באנגלית (או להפך) | `akuo` במקום `שלום` | `fix_layout` |
| עברית הפוכה שהועתקה מ-PDF | `םולש` במקום `שלום` | `fix_reversed` |
| שמות קבצים ותיקיות בג'יבריש אחרי חילוץ ZIP | `Öîàì.txt` | `fix_filenames` |
| שמות שהאותיות שלהם הפכו ל-`?` או ל-`_` | `____.txt` | `restore_names_from_zip` או `rename_path` |

אם לא ברור מה הבעיה בתיקייה, `scan_folder` בודק אותה ומציין לכל ממצא את הכלי שמתקן אותו.

## התחלה מהירה

1. מורידים את הפרויקט ומתקינים את התלויות:

   ```
   git clone <כתובת הפרויקט> D:\Tools\HebrewDoctorMCP
   cd D:\Tools\HebrewDoctorMCP
   uv sync
   ```

2. יוצרים קובץ הגדרות ומכניסים בו את התיקיות שהשרת רשאי לגשת אליהן:

   ```
   copy .env.example .env
   ```

   ב-`.env` משנים את השורה `HEBREW_DOCTOR_ALLOWED_DIRS=...`.

3. מוסיפים את השרת ל-Claude Desktop (פירוט ב[חיבור ל-Claude Desktop](#חיבור-ל-claude-desktop)).
4. סוגרים את Claude Desktop לגמרי ופותחים מחדש.

## בטיחות

- **רק תיקיות שאישרתם.** השרת ניגש רק לתיקיות שב-`HEBREW_DOCTOR_ALLOWED_DIRS`. כל נתיב אחר נדחה, גם אם הוא מגיע דרך `..` או קיצור דרך. בלי ההגדרה הזו השרת לא ניגש לשום קובץ.
- **תצוגה מקדימה קודם.** כל כלי שמשנה קבצים מקבל `dry_run`, שערכו `true` כברירת מחדל: הוא רק מראה מה ישתנה. השינוי מתבצע רק בקריאה חוזרת עם `dry_run=false`, אחרי שאישרתם.
- **גיבוי וביטול.** לפני כל שינוי בתוכן קובץ נשמר גיבוי, וכל פעולה נרשמת ביומן עם מזהה (`op_id`). `undo` מחזיר את המצב הקודם. קובץ שערכתם אחרי התיקון לא נדרס בביטול: הוא מופיע ברשימת `skipped` עם מיקום הגיבוי.
- **קבצים שכבר תקינים, או שלא ברור שהם בעברית, לא משתנים.**
- **פעולה שנעצרת באמצע לא משאירה קובץ שבור.** כשזמן הכלי נגמר, הוא נעצר בין קובץ לקובץ. מה שהושלם נשמר ביומן וניתן לביטול.
- **בלי shell.** אם השרת מריץ תוכנה חיצונית, הפקודה נבנית כרשימת ארגומנטים ומורצת בלי shell, כך שתווים כמו `&&` או `|` בנתיב לא מריצים כלום.
- **תשובה ארוכה מדי נחתכת, ומסומנת.** החיתוך הוא רק בתשובה ל-Claude, לא בקבצים או בלוח. ראו [גודל התשובה](#גודל-התשובה).

## דרישות

- Windows (השרת נבדק על Windows 11. רוב הקוד אינו תלוי במערכת ההפעלה, אבל לא נבדק במערכות אחרות).
- [uv](https://docs.astral.sh/uv/getting-started/installation/), שמתקין בעצמו את Python 3.11 ומעלה ואת התלויות.
- Claude Desktop או Claude Code.

## התקנה והגדרות

### התקנה

- **לפיתוח, או להרצה מתיקיית הפרויקט:** `uv sync`. כך Claude מריץ את השרת עם `uv --directory <תיקיית הפרויקט> run hebrew-doctor`.
- **לשימוש בלבד, כפקודה במחשב:** `uv tool install .`. אחרי זה הפקודה `hebrew-doctor` זמינה בכל מקום.

את הנתיב המלא של `uv` מוצאים כך, כי Claude Desktop לא תמיד מוצא אותו לבד:

```
where.exe uv
```

בדרך כלל זה `C:\Users\<שם המשתמש>\.local\bin\uv.exe`.

### קובץ ‎.env

כל ההגדרות נקראות מהקובץ `.env` שבתיקיית הפרויקט (לא מהתיקייה שממנה מריצים). הקובץ `.env.example` מכיל את כל ההגדרות עם ערכי ברירת המחדל: מעתיקים אותו ל-`.env` ומשנים את מה שצריך.

| הגדרה | חובה | ברירת מחדל | תפקיד |
|---|---|---|---|
| `HEBREW_DOCTOR_ALLOWED_DIRS` | כן | (ריק) | התיקיות שהשרת רשאי לגשת אליהן, מופרדות ב-`;` |
| `HEBREW_DOCTOR_DATA_DIR` | לא | `%LOCALAPPDATA%\hebrew-doctor` | איפה לשמור את היומן והגיבויים |
| `HEBREW_DOCTOR_MAX_ITEMS` | לא | `50` | כמה פריטים מוצגים בכל רשימה בתשובה (1–500) |
| `HEBREW_DOCTOR_MAX_FIELD_CHARS` | לא | `1000` | האורך המרבי של מחרוזת אחת בתשובה |
| `HEBREW_DOCTOR_MAX_TEXT_CHARS` | לא | `20000` | האורך המרבי של `text` שמחזירים `fix_layout` ו-`fix_reversed` |
| `HEBREW_DOCTOR_MAX_OUTPUT_BYTES` | לא | `65536` | הגודל המרבי של תשובה שלמה, ב-JSON בקידוד UTF-8 |
| `HEBREW_DOCTOR_MAX_FILE_SIZE_MB` | לא | `50` | קבצי טקסט גדולים מזה לא נבדקים |
| `HEBREW_DOCTOR_MAX_EXTRACT_GB` | לא | `2` | הגודל המרבי של תוכן ZIP שמותר לחלץ |
| `HEBREW_DOCTOR_TOOL_TIMEOUT` | לא | `120` | שניות שכלי רשאי לרוץ לפני שהוא נעצר |
| `HEBREW_DOCTOR_EXTRACT_TIMEOUT` | לא | `600` | שניות ל-`extract_zip_hebrew` ול-`restore_names_from_zip` |
| `HEBREW_DOCTOR_COMMAND_TIMEOUT` | לא | `30` | שניות שתוכנה חיצונית רשאית לרוץ |
| `HEBREW_DOCTOR_MAX_WORKERS` | לא | `4` | כמה עבודות קריאה (דיסק, ZIP, לוח) רצות במקביל (1–32) |

- **סדר העדיפויות:** משתנה סביבה אמיתי (למשל מ-`env` שבהגדרות Claude) גובר על `.env`, ו-`.env` גובר על ברירת המחדל.
- **ערך לא תקין** (למשל `HEBREW_DOCTOR_MAX_ITEMS=abc`) עוצר את השרת כבר בהפעלה, עם הודעה שמציינת את ההגדרה.
- הקובץ `.env` לא נשמר ב-git, כי הוא מכיל נתיבים אישיים.

בתיקיית הנתונים:

- `journal.jsonl`: יומן הפעולות, שורה לכל פעולה.
- `backups\<op_id>\`: הגיבויים של כל פעולה.

## חיבור ל-Claude Desktop

1. ב-Claude Desktop: **Settings ← Developer ← Edit Config**. נפתח הקובץ `claude_desktop_config.json` (הוא נמצא ב-`%APPDATA%\Claude\`).
2. מוסיפים את השרת. אם כבר יש בקובץ `mcpServers`, מוסיפים רק את הכניסה `hebrew-doctor` בתוכו:

   ```json
   {
     "mcpServers": {
       "hebrew-doctor": {
         "command": "C:\\Users\\<שם המשתמש>\\.local\\bin\\uv.exe",
         "args": ["--directory", "D:\\Tools\\HebrewDoctorMCP", "run", "hebrew-doctor"]
       }
     }
   }
   ```

   - בקובץ JSON כל `\` נכתב כפול: `\\`.
   - `--directory` חייב להיות הנתיב **המלא והמדויק** של תיקיית הפרויקט. נתיב שגוי הוא הסיבה הנפוצה לכך שהשרת לא מתחבר.
   - התיקיות המאושרות נקראות מ-`.env`. אפשר גם להוסיף `"env": {"HEBREW_DOCTOR_ALLOWED_DIRS": "D:\\Documents"}`, והוא יגבר על `.env`.
3. סוגרים את Claude Desktop לגמרי (גם מאזור ההודעות שליד השעון) ופותחים מחדש.
4. בודקים שהשרת מחובר: בתפריט הכלים של שיחה חדשה אמור להופיע `hebrew-doctor`.

## חיבור ל-Claude Code

יוצרים בתיקיית הפרויקט קובץ בשם `.mcp.json`:

```json
{
  "mcpServers": {
    "hebrew-doctor": {
      "command": "C:\\Users\\<שם המשתמש>\\.local\\bin\\uv.exe",
      "args": ["--directory", "D:\\Tools\\HebrewDoctorMCP", "run", "hebrew-doctor"]
    }
  }
}
```

הקובץ לא נשמר ב-git, כי הוא מכיל נתיבים מקומיים. אחרי שינוי בקוד או בהגדרות, מחברים מחדש את השרת עם `/mcp`.

## מבנה התשובה

כל כלי מחזיר את אותו מבנה, גם בהצלחה וגם בשגיאה:

| שדה | תוכן |
|---|---|
| `success` | `true` או `false` |
| `status` | מה קרה (טבלה בהמשך) |
| `message` | משפט קצר שמתאר מה קרה |
| `data` | התוצאה של הכלי. השדות שלו מתוארים אצל כל כלי |
| `error` | בשגיאה: `code`, `message`, `hint` (מה לעשות עכשיו) ו-`details` (בקלט לא תקין: השדות השגויים). בהצלחה: `null` |
| `truncated` | `true` אם משהו בתשובה נחתך |
| `truncation` | כשנחתך: `fields` (איפה), `original_bytes`, `returned_bytes` |

| `status` | מתי |
|---|---|
| `preview` | `dry_run=true` ויש מה לשנות. שום דבר עוד לא השתנה |
| `no_changes` | אין מה לתקן |
| `success` | הכול בוצע. ב-`data.op_id` המזהה לביטול |
| `partial` | חלק בוצע וחלק נכשל (`success` הוא `true`; הכישלונות ב-`data.failed`) |
| `error` | `success` הוא `false`, והפרטים ב-`error` |

כל רשימה בתשובה היא `{"total", "items", "truncated"}`: `total` הוא המספר האמיתי, ו-`items` מכיל עד `HEBREW_DOCTOR_MAX_ITEMS` פריטים.

דוגמה, תצוגה מקדימה של `fix_encoding`:

```json
{
  "success": true,
  "status": "preview",
  "message": "1 file(s) would be converted to UTF-8.",
  "data": {
    "to_fix": {"total": 1, "truncated": false, "items": [
      {"path": "D:\\Docs\\list.csv", "problem": "legacy_cp1255", "confidence": "high",
       "before": "ùí,èìôåï", "after": "שם,טלפון", "note": "Old Windows Hebrew encoding (cp1255). ..."}
    ]},
    "left_alone": {"total": 0, "items": [], "truncated": false},
    "fixed": null, "failed": [], "op_id": null
  },
  "error": null,
  "truncated": false,
  "truncation": null
}
```

דוגמה, שגיאה:

```json
{
  "success": false,
  "status": "error",
  "message": "'C:\\Windows' is outside the allowed folders (D:\\Docs).",
  "data": null,
  "error": {
    "code": "outside_allowed",
    "message": "'C:\\Windows' is outside the allowed folders (D:\\Docs).",
    "hint": "Use a path inside: D:\\Docs. Or ask the user to add the folder to HEBREW_DOCTOR_ALLOWED_DIRS.",
    "details": null
  },
  "truncated": false,
  "truncation": null
}
```

## הכלים

| כלי | מה הוא עושה | משנה קבצים |
|---|---|---|
| `scan_folder` | בודק תיקייה ומדווח על כל סוגי הבעיות | לא |
| `fix_encoding` | ממיר קבצי טקסט עבריים ל-UTF-8 | כן |
| `fix_layout` | מתקן טקסט שהוקלד בשפת מקלדת לא נכונה | לא |
| `fix_reversed` | הופך חזרה עברית הפוכה | רק כשמקבל `path` |
| `fix_filenames` | משנה שמות קבצים ותיקיות שהפכו לג'יבריש | כן |
| `restore_names_from_zip` | משחזר שמות שהאותיות שלהם אבדו, לפי ה-ZIP המקורי | כן |
| `extract_zip_hebrew` | מחלץ ZIP מחדש עם שמות עבריים נכונים | כן |
| `rename_path` | משנה שם של קובץ או תיקייה לשם שאתם נותנים | כן |
| `list_operations` | מציג את הפעולות האחרונות ואת ה-`op_id` שלהן | לא |
| `undo` | מבטל פעולה לפי ה-`op_id` שלה | כן |

כל נתיב חייב להיות מלא (למשל `D:\Docs\list.csv`) ובתוך התיקיות המאושרות. מרכאות סביב נתיב מוסרות לבד.

### scan_folder

בודק תיקייה בלי לשנות דבר, ומדווח על: קבצי טקסט בקידוד שגוי, קבצים עם שורות עבריות הפוכות, שמות בג'יבריש ושמות שהאותיות שלהם אבדו. זו נקודת ההתחלה כשלא ברור מה הבעיה.

| פרמטר | סוג | ברירת מחדל | תיאור |
|---|---|---|---|
| `path` | string | חובה | נתיב מלא של תיקייה |
| `recursive` | boolean | `true` | לבדוק גם תת-תיקיות |

**ב-`data`:** `folder`, `encoding_problems`, `reversed_text`, `broken_names`, `lost_names`, `skipped_large_files` (קבצים שדולגו בגלל גודלם), ו-`fix_with`: הכלי שמתקן כל סוג ממצא.

**שגיאות אופייניות:** `not_a_folder`, `outside_allowed`. בתיקייה גדולה מאוד: `timeout`, ובו `data.partial_results` עם מה שנמצא עד אז.

### fix_encoding

ממיר ל-UTF-8 קבצי טקסט עבריים שמוצגים בג'יבריש (`ùìåí` או `×©×œ×•×`), למשל CSV שנפתח רע באקסל, כתוביות `.srt` ישנות או קובצי `.txt` ישנים. לקובצי CSV מוסיף חתימת UTF-8 כדי ש-Excel יציג אותם נכון. עובד על קובץ אחד או על תיקייה שלמה.

| פרמטר | סוג | ברירת מחדל | תיאור |
|---|---|---|---|
| `path` | string | חובה | נתיב מלא של קובץ או תיקייה |
| `recursive` | boolean | `true` | בתיקייה: לטפל גם בתת-תיקיות |
| `dry_run` | boolean | `true` | `true`: רק להראות מה ישתנה. `false`: לשנות באמת |

**ב-`data`:** `to_fix` (לכל קובץ: `problem`, `confidence`, `before`, `after`, `note`), `left_alone` (קבצים שלא ברור שהם בעברית), ואחרי שינוי גם `fixed`, `failed` ו-`op_id`.

**שגיאות אופייניות:** `not_found`, `file_locked` (הקובץ פתוח באקסל), `timeout` (ובו `data.done`, `data.total` ו-`data.op_id` של מה שכבר הומר).

### fix_layout

מתקן טקסט שהוקלד בשפת מקלדת לא נכונה: `akuo` הופך ל-`שלום`, ו-`יקךךם` הופך ל-`hello`. משנה רק את המילים השגויות; מילים תקינות, מספרים וקישורים נשארים. לא משנה קבצים. לעברית הפוכה (`םולש`) משתמשים ב-`fix_reversed`.

| פרמטר | סוג | ברירת מחדל | תיאור |
|---|---|---|---|
| `text` | string | (ריק) | הטקסט לתיקון |
| `use_clipboard` | boolean | `false` | לקחת את הטקסט מהלוח במקום מ-`text` |
| `direction` | string | `auto` | `auto` (החלטה לכל מילה), `to_hebrew` או `to_english` |
| `write_clipboard` | boolean | `false` | לשים את הטקסט המתוקן בלוח (במקום מה שהיה בו) |

צריך לתת בדיוק אחד מבין `text` ו-`use_clipboard`.

**ב-`data`:** `text` (הטקסט המתוקן), `changes` (לכל מילה: `before`, `after`), `written_to_clipboard`.

**שגיאות אופייניות:** `invalid_input` (גם `text` וגם `use_clipboard`, או `direction` לא מוכר), `clipboard_error`.

### fix_reversed

הופך חזרה עברית שיצאה הפוכה, בדרך כלל בהעתקה מ-PDF: `םולש` הופך ל-`שלום`. רק העברית מתהפכת; מספרים, אנגלית ותאריכים נשארים נכונים, וסוגריים מתהפכים. שורות שכבר תקינות לא משתנות. עובד על טקסט, על הלוח או על קובץ. לטקסט בסגנון `akuo` משתמשים ב-`fix_layout`.

| פרמטר | סוג | ברירת מחדל | תיאור |
|---|---|---|---|
| `text` | string | (ריק) | הטקסט לתיקון |
| `path` | string | (ריק) | נתיב מלא של קובץ טקסט בקידוד UTF-8, במקום טקסט |
| `use_clipboard` | boolean | `false` | לקחת את הטקסט מהלוח |
| `force` | boolean | `false` | להפוך כל שורה עברית (כשידוע שהטקסט בא מ-PDF) |
| `write_clipboard` | boolean | `false` | לשים את הטקסט המתוקן בלוח |
| `dry_run` | boolean | `true` | רק לקובץ: `true` מראה מה ישתנה, `false` משנה באמת |

צריך לתת בדיוק אחד מבין `text`, `path` ו-`use_clipboard`.

**ב-`data`:** `text` (לטקסט וללוח) או `path` (לקובץ), `changed_lines` (לכל שורה: `line`, `before`, `after`), `written_to_clipboard`, ואחרי שינוי קובץ גם `op_id`.

**שגיאות אופייניות:** `needs_encoding_fix` (הקובץ לא ב-UTF-8: מריצים קודם `fix_encoding`), `not_a_file`, `invalid_input`.

### fix_filenames

משנה שמות קבצים ותיקיות שהפכו לג'יבריש, בדרך כלל אחרי חילוץ ZIP: `Öîàì.txt`, `∙∞σφ.txt` או `╫⌐╫£╫ò╫¥.txt`. עובד על קובץ אחד או על תיקייה (כולל השם של התיקייה עצמה). שמות שהאותיות שלהם הפכו ל-`?` אי אפשר לנחש: הם מופיעים ב-`lost_names`, ומשחזרים אותם עם `restore_names_from_zip`.

| פרמטר | סוג | ברירת מחדל | תיאור |
|---|---|---|---|
| `path` | string | חובה | נתיב מלא של קובץ או תיקייה |
| `recursive` | boolean | `true` | לטפל גם בתת-תיקיות |
| `dry_run` | boolean | `true` | `true`: רק להראות את השמות החדשים. `false`: לשנות באמת |

**ב-`data`:** `renames` (לכל שם: `path`, `new_name`, `reason`), `lost_names`, ואחרי שינוי גם `renamed`, `failed` ו-`op_id`.

**שגיאות אופייניות:** `file_locked` (קובץ פתוח בתוכנה אחרת: הוא מופיע ב-`failed`, והסטטוס `partial`), `timeout`.

### restore_names_from_zip

משחזר שמות שהאותיות שלהם אבדו (`____.txt`, `????`) מקובץ ה-ZIP המקורי. כל קובץ מותאם ל-ZIP לפי מקומו בעץ התיקיות והאותיות ששרדו; כשכמה קבצים מתאימים, התוכן והגודל מכריעים. השמות משתנים במקום, בלי לחלץ מחדש, כך ששינויים שעשיתם בקבצים נשמרים.

| פרמטר | סוג | ברירת מחדל | תיאור |
|---|---|---|---|
| `folder` | string | חובה | נתיב מלא של התיקייה שחולצה |
| `zip_path` | string | (ריק) | ה-ZIP המקורי. בלעדיו השרת מחפש אותו בתיקיית האב ובתיקיות המאושרות |
| `dry_run` | boolean | `true` | `true`: רק להראות את השמות. `false`: לשנות באמת |

**ב-`data`:** `zip` (ה-ZIP שנמצא, או `null`), `renames`, `unclear` (התאמות לא ברורות, לא משתנות), `not_found_in_zip`, `lost_names` (כשלא נמצא ZIP), ואחרי שינוי גם `renamed`, `failed` ו-`op_id`.

**שגיאות אופייניות:** `bad_zip`, `not_a_folder`, `timeout` (מוגבל ב-`HEBREW_DOCTOR_EXTRACT_TIMEOUT`).

### extract_zip_hebrew

מחלץ ZIP מחדש, הפעם עם שמות עבריים נכונים, לתיקייה חדשה או ריקה בלבד. נתיבים שמנסים לצאת מתיקיית היעד מדולגים, ו-ZIP גדול מ-`HEBREW_DOCTOR_MAX_EXTRACT_GB` נדחה.

| פרמטר | סוג | ברירת מחדל | תיאור |
|---|---|---|---|
| `zip_path` | string | חובה | נתיב מלא של קובץ ה-ZIP |
| `dest` | string | חובה | נתיב מלא של תיקייה חדשה או ריקה |
| `dry_run` | boolean | `true` | `true`: רק להראות מה יחולץ. `false`: לחלץ באמת |

**ב-`data`:** `zip`, `dest`, `names_encoding` (הקידוד שזוהה לשמות), `files`, `total_size`, `examples`, `skipped`, ואחרי חילוץ גם `problems` ו-`op_id`. ביטול עם `undo` מוחק את מה שחולץ (קבצים שנערכו מאז נשמרים).

**שגיאות אופייניות:** `extract_failed` (התיקייה לא ריקה, או ה-ZIP גדול מדי), `bad_zip`, `timeout`. חילוץ שנעצר לא משאיר קובץ חלקי.

### rename_path

משנה שם של קובץ או תיקייה אחת לשם שאתם נותנים, כשאי אפשר לשחזר אותו אוטומטית (האותיות אבדו ואין ZIP). תווים ש-Windows לא מרשה מוחלפים (`"` הופך ל-`״`). אם השם תפוס, נוסף מספר.

| פרמטר | סוג | ברירת מחדל | תיאור |
|---|---|---|---|
| `path` | string | חובה | נתיב מלא של הקובץ או התיקייה |
| `new_name` | string | חובה | השם החדש בלבד, בלי תיקיות (לא `/`, `\`, `.` או `..`) |
| `dry_run` | boolean | `true` | `true`: רק להראות את השם. `false`: לשנות באמת |

**ב-`data`:** `old_path`, `new_path`, ואחרי שינוי גם `op_id` ו-`failed`.

**שגיאות אופייניות:** `invalid_input` (שם עם תיקיות), `not_found`, `file_locked`.

### list_operations

מציג את השינויים האחרונים שהשרת עשה, מהחדש לישן, עם ה-`op_id` שלהם. משתמשים בו כדי למצוא את ה-`op_id` לביטול.

| פרמטר | סוג | ברירת מחדל | תיאור |
|---|---|---|---|
| `limit` | integer | `20` | כמה פעולות להציג (1–200) |

**ב-`data`:** `operations` (לכל פעולה: `op_id`, `tool`, `description`, `time`, `changes`, `undone`).

**שגיאות אופייניות:** `invalid_input` (`limit` מחוץ לטווח).

### undo

מבטל שינוי קודם: מחזיר קבצים מהגיבוי ומחזיר שמות קודמים. קבצים שערכתם אחרי השינוי לא נדרסים: הם מופיעים ב-`skipped` עם מיקום הגיבוי. ביטול לא נעצר באמצע בגלל מגבלת זמן, כי ביטול חלקי גרוע מביטול איטי.

| פרמטר | סוג | ברירת מחדל | תיאור |
|---|---|---|---|
| `op_id` | string | חובה | ה-`op_id` מתשובה של כלי או מ-`list_operations`, בצורה `20261215-101500-a1b2` |

**ב-`data`:** `op_id`, `restored`, `skipped`.

**שגיאות אופייניות:** `op_not_found`, `already_undone`, `undo_failed`.

## קודי שגיאה

לכל שגיאה יש `code` קבוע ו-`hint` שאומר ל-Claude מה לעשות כדי להתקדם.

| קוד | מתי | מה עושים |
|---|---|---|
| `invalid_input` | קלט לא תקין (השדות ב-`details`) | מתקנים את השדות וקוראים שוב |
| `not_configured` | `HEBREW_DOCTOR_ALLOWED_DIRS` ריק | מגדירים אותו ב-`.env` ומפעילים מחדש את Claude |
| `outside_allowed` | הנתיב מחוץ לתיקיות המאושרות | נתיב בתוך התיקיות המאושרות, או הוספת התיקייה להגדרה |
| `not_found` | הנתיב לא קיים | בודקים את האיות; `scan_folder` על תיקיית האב |
| `not_a_folder` | ניתן קובץ במקום תיקייה | נותנים נתיב של תיקייה |
| `not_a_file` | ניתנה תיקייה במקום קובץ | נותנים נתיב של קובץ |
| `needs_encoding_fix` | `fix_reversed` על קובץ שאינו UTF-8 | `fix_encoding` קודם, ואז שוב `fix_reversed` |
| `file_locked` | הקובץ פתוח בתוכנה אחרת | סוגרים אותו (למשל באקסל) וקוראים שוב |
| `file_error` | שגיאת קובץ אחרת | בודקים שהקובץ קיים ואינו לקריאה בלבד |
| `bad_zip` | ה-ZIP פגום או שאינו ZIP | עותק אחר של הקובץ |
| `extract_failed` | תיקיית היעד לא ריקה, או ZIP גדול מדי | תיקיית יעד חדשה או ריקה |
| `clipboard_error` | אין גישה ללוח | מעבירים את הטקסט ב-`text` |
| `op_not_found` | `op_id` לא מוכר | `list_operations` לקבלת מזהים תקינים |
| `already_undone` | הפעולה כבר בוטלה | אין מה לעשות |
| `undo_failed` | הביטול נכשל | `list_operations` לבדיקה, ואז ניסיון נוסף |
| `timeout` | הזמן נגמר (`data` מראה כמה הושלם) | קוראים שוב על אותו נתיב (מה שתוקן מדולג), או על תיקייה קטנה יותר |
| `shutting_down` | השרת נסגר באמצע | קוראים שוב אחרי שהוא עולה |
| `invalid_command` | באג בשרת: פקודה שאינה רשימת מחרוזות | מדווחים על הבאג |
| `command_not_found` | תוכנה חיצונית לא מותקנת | מתקינים אותה ומוודאים שהיא ב-PATH |
| `command_timeout` | תוכנה חיצונית לא ענתה בזמן | ניסיון נוסף |
| `command_failed` | תוכנה חיצונית החזירה שגיאה | קוראים את השגיאה בהודעה |
| `internal_error` | שגיאה לא צפויה | ניסיון נוסף; הפרטים נכתבים רק ליומן של השרת (stderr) |

## מגבלות

- `fix_encoding` ו-`scan_folder` בודקים רק קבצים עם הסיומות: `.txt`, `.csv`, `.srt`, `.sub`, `.vtt`, `.md`, `.html`, `.htm`, `.xml`, `.json`, `.ini`, `.log`.
- קבצים גדולים מ-`HEBREW_DOCTOR_MAX_FILE_SIZE_MB` (50MB) לא נבדקים ומופיעים ברשימת הקבצים שדולגו.
- `fix_reversed` על קובץ עובד רק על קבצי UTF-8.
- `restore_names_from_zip` משנה רק שמות שההתאמה שלהם ברורה.

### זמן ריצה

כלי שרץ יותר מ-`HEBREW_DOCTOR_TOOL_TIMEOUT` שניות (120; ל-ZIP: `HEBREW_DOCTOR_EXTRACT_TIMEOUT`, 600) נעצר בין פריט לפריט ומחזיר `timeout`. מה שהושלם נשמר ביומן, ה-`op_id` שלו מופיע ב-`data`, וקריאה חוזרת ממשיכה מאיפה שנעצר. בזמן שכלי ארוך רץ, השרת ממשיך לענות לבקשות אחרות.

### גודל התשובה

- כל רשימה מוצגת עד `HEBREW_DOCTOR_MAX_ITEMS` פריטים, ו-`total` מראה את המספר האמיתי.
- מחרוזת ארוכה מ-`HEBREW_DOCTOR_MAX_FIELD_CHARS` נחתכת, ו-`text` נחתך ב-`HEBREW_DOCTOR_MAX_TEXT_CHARS`. מחרוזת שנחתכה מסתיימת ב-`…[cut N chars]`.
- תשובה שלמה גדולה מ-`HEBREW_DOCTOR_MAX_OUTPUT_BYTES` מקוצרת עד שהיא נכנסת. `success`, `status`, `op_id` ו-`hint` לא נחתכים לעולם.
- בכל חיתוך `truncated` הוא `true`, ו-`truncation.fields` מראה מה נחתך. כש-`text` נחתך, ההודעה מציעה `write_clipboard=true`, כדי לקבל את הטקסט המלא בלוח.

## דוגמאות לבקשות

- "תבדוק מה לא בסדר בתיקייה `D:\Downloads\דוחות`"
- "הקובץ `D:\Documents\רשימה.csv` נפתח באקסל בג'יבריש, תתקן אותו"
- "העתקתי טקסט מ-PDF והוא יצא הפוך, תתקן את מה שבלוח"
- "חילצתי ZIP והשמות יצאו סימני שאלה, הנה הקובץ המקורי: `D:\Downloads\reports.zip`"
- "תבטל את הפעולה האחרונה"

Claude יציג קודם תצוגה מקדימה, ויבצע את השינוי רק אחרי שתאשרו.

## פתרון בעיות

- **השרת לא מופיע ב-Claude.** בודקים ש-`--directory` הוא הנתיב המדויק של תיקיית הפרויקט, ש-`command` הוא הנתיב המלא של `uv.exe`, וש-Claude Desktop נסגר לגמרי לפני שנפתח מחדש. בדיקה ידנית: `uv --directory <תיקיית הפרויקט> run hebrew-doctor` צריך לפעול בלי שגיאה (ולחכות לקלט; יוצאים עם Ctrl+C).
- **השרת יוצא מיד עם הודעה על הגדרה לא תקינה.** ערך שגוי ב-`.env`: ההודעה מציינת איזו הגדרה.
- **`not_configured`.** אין `.env`, או ש-`HEBREW_DOCTOR_ALLOWED_DIRS` ריק בו.
- **`outside_allowed`.** מוסיפים את התיקייה ל-`HEBREW_DOCTOR_ALLOWED_DIRS` (מופרדת ב-`;`) ומפעילים מחדש.
- **`file_locked`.** הקובץ פתוח באקסל, ב-Word או בתוכנה אחרת: סוגרים וקוראים שוב.
- **`timeout` בתיקייה גדולה.** קוראים שוב (מה שתוקן מדולג), עובדים על תת-תיקייה, או מגדילים את `HEBREW_DOCTOR_TOOL_TIMEOUT`.
- **איפה היומן והגיבויים?** ב-`HEBREW_DOCTOR_DATA_DIR`, ואם הוא ריק ב-`%LOCALAPPDATA%\hebrew-doctor`.

## פיתוח

### השכבות

```
main.py  →  tools/  →  logic/  →  utils/  →  models/
```

כל שכבה מייבאת רק מהשכבות שמתחתיה. הבדיקה `tests/test_layers.py` נכשלת אם הכלל נשבר.

| שכבה | תפקיד | אין בה |
|---|---|---|
| `tools/` | הגדרות הכלים: מה ש-Claude רואה. בונה את מודל הקלט, קוראת ל-`logic` דרך `to_thread`, ובונה את התשובה | לולאות על קבצים, גישה לדיסק, החלטות על עברית |
| `logic/` | הלוגיקה העסקית: זיהוי, המרה, תכנון שינויי שמות, התאמה ל-ZIP, יומן וביטול, מדיניות התיקיות המאושרות | MCP, מבנה התשובה, מודלי הקלט |
| `utils/` | כלים כלליים שאינם קשורים לעברית או ל-MCP: נתיבים, כתיבה אטומית, ניסיונות חוזרים, מגבלת זמן, threads, תהליכים, לוח, חיתוך תשובות | ייבוא מ-`logic/` או מ-`tools/` |
| `models/` | נתונים: dataclasses, TypedDict, מודלי pydantic, שגיאות | לוגיקה או I/O |

```
src/hebrew_doctor/
  main.py           נקודת הכניסה: רושם את הכלים ומפעיל את השרת
  server.py         אובייקט השרת וההוראות ל-Claude
  config.py         ההגדרות מ-.env
  tools/            scan, encoding, text, filenames, history
                    _framework.py (respond, ok, fail, מיפוי שגיאות), _presenters.py, _args.py
  logic/            hebrew, encoding, layout, reverse, scan, filenames, zip_names, journal, safety
  utils/            paths, fs, retry, deadline, concurrency, process, clipboard, output
  models/           errors, response, inputs, outputs, results, filenames, scan, journal
tests/              logic/, utils/, tools/ (יחידה, עם mocks), integration/ (דרך השרת), ובדיקות כללים
scripts/            כלי עזר לפיתוח
```

- **async:** כל כלי הוא `async def`. עבודה חוסמת (דיסק, ZIP, לוח) רצה ב-thread דרך `await to_thread(...)`, כך שהשרת לא נתקע. כלים שמשנים קבצים מחכים ל-`exclusive_write()`, כך ששתי פעולות לא משנות קבצים באותו זמן.
- **טיפוסים:** כל הקוד, כולל הבדיקות, עובר `mypy --strict`.

### הוספת כלי

1. מודל קלט ב-`models/inputs.py` ומודל `data` ב-`models/outputs.py`.
2. הלוגיקה כפונקציה רגילה (sync) ב-`logic/`.
3. פונקציה ב-`tools/` עם `@server.tool()` ו-`@respond()`, שמחזירה `ToolResponse[...]` עם `ok(...)`.
4. בדיקה, וסעיף `### <שם הכלי>` כאן ב-README (`tests/test_readme.py` בודק שכל כלי מתועד).

### הרצת הבדיקות

```
uv run pytest
```

זה הכול: אין צורך ב-`.env`, במשתני סביבה או בהתקנה מראש. `uv` מתקין את התלויות בהרצה הראשונה. הבדיקות לא נוגעות בקבצים, בלוח או ביומן האמיתיים שלכם: כל בדיקה עובדת בתיקייה זמנית, עם לוח מדומה ובלי המתנות אמיתיות. בין הבדיקות יש גם בדיקת `mypy`, בדיקת שכבות, בדיקה שאין shell ובדיקה שה-README מעודכן.

### בניית חבילה

```
uv build
```

נוצרים ב-`dist/` קובץ wheel וקובץ sdist. הבדיקה `tests/test_packaging.py` בונה את החבילה ובודקת את התוכן שלה.

### ניסוי ידני

הסקריפט `scripts/make_playground.py` יוצר תיקיית `playground` מלאה בקבצים עבריים שבורים מכל הסוגים: קבצים בקידוד ישן, עברית הפוכה, ZIP ששמותיו חולצו בג'יבריש ושמות שאבדו. כל הרצה מוחקת את התיקייה ויוצרת אותה מחדש, כך שאפשר להתחיל מההתחלה אחרי התיקונים.

```
uv run python scripts/make_playground.py
```

בסוף ההרצה הסקריפט מדפיס פקודה שמפעילה את [MCP Inspector](https://github.com/modelcontextprotocol/inspector) על התיקייה, כדי לנסות כל כלי בנפרד. היומן והגיבויים של הניסויים נשמרים ב-`.playground-journal`.
