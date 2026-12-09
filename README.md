# Chlebowy — Oferta Świąteczna

Panel zarządzania klientami, zamówieniami i odbiorami na 23.12 (do 19:00) oraz 24.12 (do 12:00).

## Uruchomienie

Wymagania: Python 3.10+ oraz działający PostgreSQL. Plik `bakery.db` (SQLite) nie jest używany przez obecną aplikację.

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:DATABASE_URL = 'postgresql://USER:PASSWORD@localhost:5432/bakery'
.venv\Scripts\python.exe app.py
```

Baza `bakery` musi już istnieć. Otwórz http://localhost:5000. Na serwerze Linux `Procfile` uruchamia `gunicorn app:app`. Ustaw `DATABASE_URL` w środowisku hostingu.

## Oferta i aktualizacja istniejącej bazy

Źródłem katalogu jest `OFFER` w `app.py`: 10 wariantów chleba i 7 słodkich wypieków, zgodnie ze świąteczną ofertą. Panettone 300 g kosztuje 55 zł, a 500 g — 75 zł.

Przed pierwszym uruchomieniem nowej wersji wykonaj kopię PostgreSQL. Przy uruchomieniu aplikacja automatycznie:

- dodaje brakujące kolumny;
- zapisuje dotychczasowe ceny w istniejących zamówieniach;
- aktualizuje katalog i dezaktywuje poprzednią ofertę;
- zachowuje klientów i zamówienia, również na nieaktywne produkty;
- wyrównuje dzień odbioru zamówienia z dniem przypisanym klientowi.

Produkty archiwalne z nieodebranymi zamówieniami pozostają widoczne w zestawieniu produkcji, ale nie można ich dodać do nowych zamówień. Nowe zamówienia przechowują cenę z momentu zapisu. Klient bez zamówień jest widoczny w tabeli klientów, ale nie w sekcji odebranych zamówień.

Panel nie ma logowania. Dostęp do wdrożenia zawierającego dane klientów należy ograniczyć na poziomie hostingu lub prywatnej sieci.

## Testy

`test_app.py` wymaga **oddzielnej, pustej bazy PostgreSQL**, do której tworzy testowe tabele i dane. Nigdy nie wskazuj bazy roboczej.

```powershell
$env:TEST_DATABASE_URL = 'postgresql://USER:PASSWORD@localhost:5432/bakery_test'
.venv\Scripts\python.exe test_app.py
```

Testy sprawdzają migrację poprzedniej oferty, zachowanie historycznych cen, katalog, zapis na 24.12, sumowanie, odbiór i usuwanie zamówień, odrzucanie niepoprawnych ilości oraz atomowy zapis wielu pozycji.
