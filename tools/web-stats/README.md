# Měření návštěvnosti sebastiancakl.cz

Soubory pro web sebastiancakl.cz (WEDOS, složka /www/stats). Bez cookies, bez externích služeb.
- `stats/hit.php` – přijímá zobrazení stránek (skript `snippet.html` vložený před `</body>` každé stránky).
- `stats/data.php` – vrací souhrn zašifrovaný veřejným klíčem; rozšifruje ho jen kontrola CRM (`tools/webstats.py`, soukromý klíč je v CRM).
- `stats/data/` – surová data po dnech, zvenku nepřístupná.
Své návštěvy vyřadíš otevřením sebastiancakl.cz/?nesledovat na každém zařízení.
