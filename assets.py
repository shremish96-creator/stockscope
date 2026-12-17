#!/usr/bin/env python3
"""Investment universes for StockScope beyond single stocks.

Stocks come live from Wikipedia's S&P 500 table. Funds, commodities futures and
crypto are curated lists here; names and prices are pulled live from Yahoo.
"""

CLASS_LABELS = {"stock": "Stocks", "fund": "Funds", "commodity": "Commodities",
                "crypto": "Crypto"}

# Liquid US-listed ETFs, a handful of the biggest index mutual funds.
FUNDS = [
    "SPY", "VOO", "VTI", "QQQ", "DIA", "IWM", "VWO", "EFA", "VGK", "EWJ", "EEM",
    "FXI", "INDA", "EWG", "EWU", "EWZ", "EWY", "MCHI", "ACWI", "VT",
    "XLK", "XLF", "XLE", "XLV", "XLI", "XLY", "XLP", "XLU", "XLB", "XLRE", "XLC",
    "SMH", "SOXX", "ARKK", "IGV", "AIQ", "BOTZ", "ROBO", "SKYY", "WCLD", "HACK",
    "TAN", "ICLN", "LIT", "XBI", "IBB", "ITA", "XAR", "JETS", "XRT", "KRE", "XME",
    "GDX", "GDXJ", "TLT", "IEF", "LQD", "HYG", "AGG", "BND", "SHY", "TIP", "EMB",
    "JNK", "GLD", "SLV", "USO", "UNG", "DBC", "PPLT", "CORN", "WEAT", "NUGT",
    "SCHD", "VYM", "VIG", "JEPI", "QYLD", "MTUM", "QUAL", "USMV", "VUG", "VTV",
    "IWF", "IWD", "MGK", "VNQ", "SCHH",
    "VFIAX", "VTSAX", "FXAIX", "VWELX", "VFORX", "VBTLX", "PRGFX", "AGTHX",
    "VIGAX", "VIMAX", "VSMAX", "FZROX", "FXNAX",
]

COMMODITIES = [
    ("GC=F", "Gold"), ("SI=F", "Silver"), ("PL=F", "Platinum"), ("PA=F", "Palladium"),
    ("HG=F", "Copper"), ("CL=F", "Crude Oil WTI"), ("BZ=F", "Brent Crude"),
    ("NG=F", "Natural Gas"), ("RB=F", "Gasoline"), ("HO=F", "Heating Oil"),
    ("ZC=F", "Corn"), ("ZW=F", "Wheat"), ("ZS=F", "Soybeans"),
    ("ZM=F", "Soybean Meal"), ("ZL=F", "Soybean Oil"), ("KC=F", "Coffee"),
    ("SB=F", "Sugar"), ("CT=F", "Cotton"), ("CC=F", "Cocoa"),
    ("LE=F", "Live Cattle"), ("HE=F", "Lean Hogs"), ("OJ=F", "Orange Juice"),
]

CRYPTO = [
    ("BTC-USD", "Bitcoin"), ("ETH-USD", "Ethereum"), ("SOL-USD", "Solana"),
    ("XRP-USD", "XRP"), ("BNB-USD", "BNB"), ("ADA-USD", "Cardano"),
    ("DOGE-USD", "Dogecoin"), ("AVAX-USD", "Avalanche"), ("LINK-USD", "Chainlink"),
    ("DOT-USD", "Polkadot"), ("LTC-USD", "Litecoin"), ("BCH-USD", "Bitcoin Cash"),
    ("XLM-USD", "Stellar"), ("TRX-USD", "TRON"), ("ATOM-USD", "Cosmos"),
    ("UNI-USD", "Uniswap"),
]

# GICS sector (Wikipedia label) -> SPDR sector ETF used as the industry benchmark
SECTOR_ETF = {
    "Information Technology": "XLK", "Technology": "XLK",
    "Financials": "XLF", "Health Care": "XLV",
    "Consumer Discretionary": "XLY", "Consumer Staples": "XLP",
    "Energy": "XLE", "Industrials": "XLI", "Materials": "XLB",
    "Utilities": "XLU", "Real Estate": "XLRE",
    "Communication Services": "XLC",
}

MARKET_BENCH = "SPY"

# Yahoo search returns nothing for some crypto tickers; query the coin name instead
NEWS_QUERY = {sym: name for sym, name in CRYPTO}
