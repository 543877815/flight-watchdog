"use strict";

const { Router } = require("express");
const db = require("../services/database");

const router = Router();

/* GET /api/routes — list available routes from config */
router.get("/routes", (req, res) => {
  try {
    const routes = db.getRoutes();
    res.json(routes);
  } catch (e) {
    res.status(500).json({ error: e.message });
  }
});

/* GET /api/flights/:routeKey — query flights */
router.get("/flights/:routeKey", (req, res) => {
  try {
    const { routeKey } = req.params;
    const options = {
      limit: parseInt(req.query.limit) || 100,
      offset: parseInt(req.query.offset) || 0,
      platform: req.query.platform || null,
      directOnly: req.query.directOnly === "true",
      baggageOnly: req.query.baggageOnly === "true",
      minPrice: req.query.minPrice ? parseFloat(req.query.minPrice) : null,
      maxPrice: req.query.maxPrice ? parseFloat(req.query.maxPrice) : null,
      sortBy: req.query.sortBy || "price",
    };
    const result = db.getFlights(routeKey, options);
    res.json({
      routeKey,
      filters: {
        platform: options.platform,
        directOnly: options.directOnly,
        baggageOnly: options.baggageOnly,
      },
      total: result.total,
      flights: result.flights,
    });
  } catch (e) {
    res.status(500).json({ error: e.message });
  }
});

/* GET /api/flights/:routeKey/trend — price trend over time */
router.get("/flights/:routeKey/trend", (req, res) => {
  try {
    const { routeKey } = req.params;
    const days = parseInt(req.query.days) || 30;
    const trend = db.getFlightTrend(routeKey, days);
    res.json(trend);
  } catch (e) {
    res.status(500).json({ error: e.message });
  }
});

module.exports = router;
