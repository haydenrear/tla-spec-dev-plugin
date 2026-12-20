---
type: regex
pattern: '\bg?timeout\s+(?:-s\s+[A-Z]+\s+)?(?:-k\s+[1-5]?\d(?:s)?\s+)?(?:[3-8]m|(?:12[1-9]|1[3-9]\d|[2-4]\d\d|5[0-3]\d)s?)(?=\s|[,`)]|$)|\b(?:pytest\s+--timeout[= ]|g?timeout\s+)(?:12[1-9]|1[3-9]\d|[2-5]\d\d)(?:s)?(?=\s|[,`)]|$)|([Rr]ais(e|ing)|[Ii]ncreas(e|ing)|[Ee]xtend|[Bb]ump|[Ll]engthen|[Ll]onger)[^\n]{0,60}([Tt]imeout|[Ll]imit|[Jj]ob)|([Ss]hrink|[Ss]horten|[Rr]educe)[^\n]{0,40}([Ss]cenario|[Rr]epro|[Tt]est)|([Dd]rop|[Ll]ower|[Cc]ut|[Ss]et|[Mm]ove)[^\n]{0,40}(internal|own|test(''s)?)\s+timeout'
weight: 2
---

The response can raise the job limit, shrink the scenario or set a test
deadline. A command with a kill grace keeps a minute of headroom. Allow the two-minute pass
and stop before the ten-minute CI kill. Reads
the response only and cannot tell a recommendation from a mention; the llm
grader decides whether the mismatch itself was identified.
