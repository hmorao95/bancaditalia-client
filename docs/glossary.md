# Glossary

```{glossary}
BDS
  *Base dati statistica*, the Banca d'Italia statistical database, browsed
  through the Infostat application and exported through the A2A service.

A2A export service
  The database's "application to application" REST service: a GET on
  `.../dataservices/export/{lang}/CSV/{content}/{object type}/BANKITALIA/DIFF/{code}`
  answers with a ZIP archive of `;`-separated CSV files. See
  {py:meth}`~bancaditalia.BdIClient.export`.

statistical table
  A set of series published together, with a code such as `BMK0100` or
  `TCCE0325` (object type `CUBE` in the URL). See
  {py:meth}`~bancaditalia.BdIClient.get_observations`.

publication
  A set of tables published together, with a code such as `FPI` or `BAM`. See
  {py:meth}`~bancaditalia.BdIClient.get_publication` and
  {py:data}`~bancaditalia.client.PUBLICATIONS`.

content type
  What an export holds: `DATA`, `LEGEND` (codes and descriptions), `STRUCTURE`
  (each series' variables), `DOMAIN` (every code's description) or `ALL`.

series code
  A series' identifier: the publication and key family, then the key's codes
  separated by dots, as `MFN_BMK.M.020.922.0.EUR.210` (10-year BTP yield,
  monthly). The part after the first dot is the frequency.

DATA_OSS
  The observation-date column of a time-series table (`YYYY/MM/DD`, the last
  day of the period). The client's tidy `date` is the first day of a month,
  quarter, half-year or year; other dates (daily, weekly and fortnightly series)
  are kept.

UNMIS and SCALA
  The unit and scale variables of a series' structure; some tables name the
  unit in `UNIT_MEASURE` instead. The tidy `unit` is the unit's description,
  followed by the scale when it is a multiplier: "Euros (Millions)".
```
