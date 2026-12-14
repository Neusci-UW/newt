"""Newt's HTML front end: pages in Newt's look (the Lessons'), drawn by the system's web view
(pywebview), fed by the same plain-Python core as the Qt app. Its tabs (static/nav.js):
Record, Stimulator, Analysis, DataPad, Single Plot, Figure Canvas, Simulators and Lessons.
Run: python -m newt.web --run

  __main__.py   the window (or --browser / --serve)
  server.py     a local web server: the page, a binary frame stream, commands (keyed)
  live.py       the live view's Python half: backend, ring buffer, min/max frames
  app.py        every page's own parts: the session's file, import/export, theme, outputs kept safe
  the rest      one module for each page's Python half: rig, record, review, stimulator, design,
                trials, charts, spikes, pad, figures, breadboard, network, lessons
  static/       newt.css (the shared look), fonts/ (IBM Plex, local), vendor/ (uPlot),
                one .html + .js per page
"""
