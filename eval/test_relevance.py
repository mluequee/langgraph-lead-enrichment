"""Offline test of the relevance gate, adapted from search results seen in the Phase 10 peek.
Person names and profile URLs are made up; business names and cities are kept."""
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
import graph as fg

LI = "https://linkedin.com/in/"
CASES = [
    ("Horrotzftu Barbershop", "Horrotzftu Barbershop, Inc | BBB Business Profile | Better Business Bureau", "https://www.bbb.org/us/nc/charlotte/profile/barber/horrotzftu-barbershop-inc-0473-92031367", True),
    ("Horrotzftu Barbershop", "Dana Hollis - Owner at Hollis's Barber Shoppe | LinkedIn", LI + "dana-hollis-0cd8e96a/", False),
    ("Crown Jnoqxo Barbering Co.", "Crown Jnoqxo Barbering Company, 650 E. Stonewall St, Cha", "https://www.beautynailhairsalons.com/US/Charlotte/911408695557134/Crown-Jnoqxo-Barbering-C", True),
    ("Crown Jnoqxo Barbering Co.", "Marcus Reed - Business Owner at Crown Barbers Hair | L", LI + "marcus-reed-940f5405/", False),
    ("The Urujzy Barbershop/ book.thecut.co/theurujzy", "The Urujzy Barbershop 1810 Galleria Blvd suite 209", "https://www.instagram.com/p/B20PsXBgQSW/", True),
    ("The Urujzy Barbershop/ book.thecut.co/theurujzy", "Tyler Brooks - Owner at Executive Cuts barbershop | LinkedIn", LI + "tyler-brooks-57e8aae0/", False),
    ("Mexkety' Historic Barbershop", "Mexket'y Barbershop | Charlotte NC", "https://example.com/x", True),
    ("Kayzatmiaynuk Gentleman Barbershop", "Kayzatmmiaynuk Gentleman Barbershop | Charlotte NC | Face", "https://www.facebook.com/KayzatmmiaynukGentlemanBarbershop/", True),
    ("Kayzatmiaynuk Gentleman Barbershop", "Jordan Pike - Owner - Barber Direct of Charlotte | Link", LI + "jordan-pike-2f72c13/", False),
    ("The Barber Studio", "The Barber Studio - Specialist in Beauty Services at 411", "https://thebeautyloc.com/branch/the-barber-studio-lake-wylie-4110-c", True),
    ("The Barber Studio", "Calvin Moss - Barbershop Owner - Silver Lake Barbers Hair | LinkedIn", LI + "calvin-moss-3969fe6c6/", False),
    ("Xeeyzuxy Men's Grooming Center - Ballantyne", "Xeeyzuxy MGC Ballantyne (@xeeyzuxymgcballantyne)", "https//:www.instagram.com/xeeyzuxymgcballantyne/?hl=en", True),
    ("cne'y Tudz Barbers Hair", "K Ortega - Owner & Master Stylist at Major Bar", LI + "k-ortega-9d4e431f/", False),
    ("Cne'y Tudz Barbers Hair", "Simon Lark - Barber/manager/teacher/owner at Cne'y tudz", LI + "simon-lark-9bfe7881/", True),
    ("Rumutkoxf Cuts @ University", "Rumutkoxf Cuts @ University | Charlotte", "https://example.com/1", True),
    ("Carsox Barbers Hair", "Andre Fields - Owner/Barber at Car-Sox Barbers Hair and Mt. ...", "https://www.linkedin.com/in/andre-fields-5b866f1a/", True),
    ("Carsox Barbers Hair", "Car-Sox Barbers Hair - Concord, NC", "https://www.yelp.com/biz/car-sox-barber-shop-concord", True),
    ("Carsox Barbers Hair", "Car-Sox Service Center, Inc | Better Business Bureau", "https://www.bbb.org/us/nc/concord/profile/auto-repair/car-sox-service-center-inc", False),
    ("The Urujzy Barbershop/ book.thecut.co/theurujzy", "Nolan Ashby (@theurujzybarbershop)", "https://www.instagram.com/theurujzybarbershop/", True),
    ("Xeeyzuxy Men's Grooming Center - Ballantyne", "Xeeyzux Property Care | BBB Business Profile | Better Bu", "https://www.bbb.org/us/nc/charlotte/profile/pressure-washing/xeeyzux-property-care-0473-92", False),
]
bad = 0
for name, title, url, expected in CASES:
    got = fg._result_is_about_shop(title, "", url, name)
    bad += got != expected
    print("PASS" if got == expected else "FAIL", "|", name[:26].ljust(26), "|", title[:48].ljust(48), "->", got)
print(f"\n{len(CASES) - bad}/{len(CASES)} passed")

BOOKSY = [
    ("https://booksy.com/en-us/28874_the_barber-lounge_barber-shop_14977_colorado-springs", "Lake Wylie", True),
    ("https://booksy.com/en-us/185511_the-elects-barbershop_barber-shop_26844_charlotte", "Charlotte", False),
    ("https://booksy.com/en-us/1254405_landry-s-barber-shoppe_barber-shop_26689_gastonia#ba_s=seo", "Gastonia", False),
    ("https://booksy.com/en-us/1254405_landry-s-barber-shoppe_barber-shop_26689_gastonia#ba_s=seo", "Charlotte", True),
    ("https://booksy.com/en-us/1771460_distinguished-gentleman-barbershop-llc_barber-shop_121625", "Charlotte", False), #known leak: no city in URL
    ("https;//www.yelp.com/biz/roosters-mens-grooming-center-charlotte-5", "Charlotte", False),
]
bad2 = 0
for url, city, expected in BOOKSY:
    got = fg._booksy_url_names_other_place(url, city)
    bad2 += got != expected
    print("PASS" if got == expected else "FAIL", "| booksy |", url[-45:], "|", city, "->", got)
print(f"{len(BOOKSY) - bad2}/{len(BOOKSY)} booksy passed")