# Imports and exports

HubSpot can read and write files of records, up to millions of rows. It works in the background: you start a job, then wait for it.

For a few thousand records, the [batch methods](batches.md) are simpler, and give you the ID of each record.

## Import a file

Tell which property receives each column:

```python
from hubwise import Client, Contact, ImportFile

with Client("token") as hs:
    result = hs.imports.run(
        ImportFile("people.csv", Contact, {"E-mail": Contact.email, "First name": Contact.firstname})
    )
    print(result.counters)  # {'TOTAL_ROWS': 120, 'CREATED_OBJECTS': 100, 'UPDATED_OBJECTS': 18, 'ERRORS': 2, ...}

    for failure in hs.imports.failures(result.id):
        print(failure.line, failure.type, failure.message)
```

`run` waits for the end. HubSpot can import some rows and refuse others, so nothing is raised: check `result.ok`.

- hubwise reads the header of CSV files. The columns you leave out are ignored, and a column that does not exist raises a `ValueError` before anything is sent. Columns can be separated by `,`, `;` or tabs.
- Excel files (`.xlsx`, `.xls`) work too, but hubwise does not open them: list every column in order, with `None` for those to ignore.
- Dates are expected as `2026-12-31`. Otherwise, pass `date_format="DAY_MONTH_YEAR"` or `"MONTH_DAY_YEAR"`.
- The content can be given as `bytes`, with a name: `ImportFile(content, Contact, {...}, name="people.csv")`.

### Create or update

By default, HubSpot updates the records that exist and creates the others. Change it with `operation="CREATE"` or `"UPDATE"`.

It finds existing records by ID (`"hs_object_id"`), by email for contacts and by domain for companies. To use another unique property, pass it as `key`:

```python
from hubwise import ImportFile

cars = ImportFile("cars.csv", "2-1234567", {"Plate": "plate", "Seats": "number_of_seats"}, key="plate")
```

:::warning

If no column identifies the records, every import creates new ones.

:::

### Several types in one file

Use the properties of another model. HubSpot creates both records of each row, and links them:

```python
from hubwise import Company, Contact, ImportFile

people = ImportFile(
    "people.csv",
    Contact,
    {"E-mail": Contact.email, "Company": Company.name, "Website": Company.domain},
)
```

### Several files

Pass them together. To link their records, map a column with `LinkTo`: it holds the value that identifies a record of the other file.

```python
from hubwise import Client, Company, Contact, ImportFile, LinkTo

with Client("token") as hs:
    result = hs.imports.run(
        ImportFile("people.csv", Contact, {"E-mail": Contact.email, "First name": Contact.firstname}),
        ImportFile("companies.csv", Company, {"Website": Company.domain, "Contact": LinkTo(Contact.email)}),
        name="December leads",
    )
```

hubwise uses the default link between both types. For another one, pass `LinkTo(Contact.email, type=...)`, with a type from [`hs.associations.types`](associations.md).

### Other options

`create_list=True` makes a list of the imported contacts, found in `result.list_id`. `marketing=True` or `False` sets their marketing status.

## Export records

```python
from pathlib import Path

from hubwise import Client, Company, Contact

with Client("token") as hs:
    export = hs.exports.run(Contact, Contact.email.contains("*@example.com"), associated=[Company])
    Path("contacts.csv").write_bytes(hs.exports.download(export.id))
```

Filters, `query` and `sort` are those of [searches](search.md), without the limit of 10,000 results. Without filters, every record is exported.

- `properties` are those of the model, unless you choose others.
- `list_id` exports the members of a [list](lists.md) instead.
- `associated` adds the IDs of linked records, of up to four types.
- `labels=True` writes what people see in HubSpot, such as "First Name", instead of the names and values of the API.
- `format` is `"CSV"`, `"XLSX"` or `"XLS"`.

Good to know:

- HubSpot makes **30 exports a day** at most, one at a time. The others wait for their turn.
- It refuses for several minutes to repeat an export that has the same name, with a `ConflictError`. hubwise gives each export a unique name: if you pass `name`, make it unique too.
- It sends a zip archive instead of a CSV file above 2 MB. Open it with `zipfile` from the standard library.
- `download` holds the whole file in memory. For a huge one, stream the address given by `hs.exports.signed_url(export.id)`. Anyone can open it for five minutes: do not log it.

## Follow the progress

Pass a function as `on_update`. It receives the state of the job each time it changes, the last one included:

```python
from hubwise import Client, Contact, Import, ImportFile


def show(job: Import) -> None:
    print(job.state, job.counters.get("TOTAL_ROWS"))


with Client("token") as hs:
    hs.imports.run(ImportFile("people.csv", Contact, {"E-mail": Contact.email}), on_update=show, timeout=3600)
```

After `timeout` seconds, `run` raises `TimeoutError`, but HubSpot continues. By default, it waits as long as needed.

To wait later, or from another process, keep the ID: `start` returns at once, and `wait`, `get` and, for imports, `cancel` take the ID.

## Do something else meanwhile

With `AsyncClient`, `run` is a coroutine, and `on_update` can be one too:

```python
import asyncio

from hubwise import AsyncClient, Contact, Import, ImportFile


async def notify(job: Import) -> None:
    print(job.state)


async def main() -> None:
    async with AsyncClient("token") as hs, asyncio.TaskGroup() as group:
        people = ImportFile("people.csv", Contact, {"E-mail": Contact.email})
        group.create_task(hs.imports.run(people, on_update=notify))
        group.create_task(hs.exports.run(Contact))


asyncio.run(main())
```

Without asyncio, run the job in a thread. The client can be shared, and the standard library calls your function at the end:

```python
from concurrent.futures import Future, ThreadPoolExecutor

from hubwise import Client, Contact, Import, ImportFile


def done(future: Future[Import]) -> None:
    print("finished:", future.result().ok)


with Client("token") as hs, ThreadPoolExecutor() as pool:
    people = ImportFile("people.csv", Contact, {"E-mail": Contact.email})
    pool.submit(hs.imports.run, people).add_done_callback(done)
    print("this runs during the import")
```

The token needs the `crm.import` and `crm.export` scopes.
