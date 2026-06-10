"use strict";

const { Router } = require("express");
const scraper = require("../services/scraper");

const router = Router();

/* GET /api/platforms — available scraper platforms */
router.get("/platforms", (req, res) => {
  try {
    const platforms = scraper.getAvailablePlatforms();
    res.json(platforms);
  } catch (e) {
    res.status(500).json({ error: e.message });
  }
});

/* POST /api/scrape — trigger scraping */
router.post("/scrape", async (req, res) => {
  try {
    const { depart, arrive, depDate, platform, returnDate } = req.body;

    if (!depart || !arrive || !depDate) {
      return res.status(400).json({
        error: "Missing required fields: depart, arrive, depDate",
      });
    }

    console.log(`[scrape] Request: ${depart}->${arrive} ${depDate} platform=${platform || "fliggy"}`);

    const result = await scraper.scrapeRoute(
      depart, arrive, depDate,
      platform || "fliggy",
      returnDate || null
    );

    res.json({
      success: result.flightCount > 0,
      ...result,
    });
  } catch (e) {
    res.status(500).json({ error: e.message });
  }
});

module.exports = router;
