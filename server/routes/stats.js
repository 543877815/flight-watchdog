"use strict";

const { Router } = require("express");
const db = require("../services/database");

const router = Router();

/* GET /api/stats/:routeKey — statistics + airline breakdown */
router.get("/stats/:routeKey", (req, res) => {
  try {
    const { routeKey } = req.params;
    const days = parseInt(req.query.days) || 30;
    const stats = db.getStats(routeKey, days);
    res.json(stats);
  } catch (e) {
    res.status(500).json({ error: e.message });
  }
});

/* GET /api/compare/:routeKey — cross-platform comparison */
router.get("/compare/:routeKey", (req, res) => {
  try {
    const { routeKey } = req.params;
    const data = db.getCompare(routeKey);
    res.json(data);
  } catch (e) {
    res.status(500).json({ error: e.message });
  }
});

module.exports = router;
