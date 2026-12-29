"""Geocoding, city lookup, and Haversine distance engine for EventScout."""

from __future__ import annotations

import json
import math
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from typing import Any

from .db import get_cached_geocode, set_cached_geocode

EARTH_RADIUS_KM = 6371.0088

# Curated preset list shown in the UI location picker (India-first + major global hubs)
PRESET_CITIES: list[dict[str, Any]] = [
    {"name": "Bengaluru", "state": "Karnataka", "country": "India", "lat": 12.9716, "lng": 77.5946},
    {"name": "Chennai", "state": "Tamil Nadu", "country": "India", "lat": 13.0827, "lng": 80.2707},
    {"name": "Hyderabad", "state": "Telangana", "country": "India", "lat": 17.3850, "lng": 78.4867},
    {"name": "Mumbai", "state": "Maharashtra", "country": "India", "lat": 19.0760, "lng": 72.8777},
    {"name": "Pune", "state": "Maharashtra", "country": "India", "lat": 18.5204, "lng": 73.8567},
    {"name": "New Delhi", "state": "Delhi", "country": "India", "lat": 28.6139, "lng": 77.2090},
    {"name": "Coimbatore", "state": "Tamil Nadu", "country": "India", "lat": 11.0168, "lng": 76.9558},
    {"name": "Kolkata", "state": "West Bengal", "country": "India", "lat": 22.5726, "lng": 88.3639},
    {"name": "Kochi", "state": "Kerala", "country": "India", "lat": 9.9312, "lng": 76.2673},
    {"name": "Ahmedabad", "state": "Gujarat", "country": "India", "lat": 23.0225, "lng": 72.5714},
    {"name": "Jaipur", "state": "Rajasthan", "country": "India", "lat": 26.9124, "lng": 75.7873},
    {"name": "Gurugram", "state": "Haryana", "country": "India", "lat": 28.4595, "lng": 77.0266},
    {"name": "Noida", "state": "Uttar Pradesh", "country": "India", "lat": 28.5355, "lng": 77.3910},
    {"name": "Jodhpur", "state": "Rajasthan", "country": "India", "lat": 26.2389, "lng": 73.0243},
    {"name": "Singapore", "state": "", "country": "Singapore", "lat": 1.3521, "lng": 103.8198},
    {"name": "London", "state": "", "country": "United Kingdom", "lat": 51.5072, "lng": -0.1276},
    {"name": "San Francisco", "state": "California", "country": "United States", "lat": 37.7749, "lng": -122.4194},
]

# Comprehensive offline-ready coordinate lookup covering Indian tech/university hubs & global cities
KNOWN_PLACES: dict[str, tuple[float, float, str]] = {
    # India — Metros & Tier-1/2 Tech & Academic Hubs
    "bengaluru": (12.9716, 77.5946, "Bengaluru, India"),
    "bangalore": (12.9716, 77.5946, "Bengaluru, India"),
    "chennai": (13.0827, 80.2707, "Chennai, India"),
    "madras": (13.0827, 80.2707, "Chennai, India"),
    "hyderabad": (17.3850, 78.4867, "Hyderabad, India"),
    "secunderabad": (17.4399, 78.4983, "Secunderabad, India"),
    "mumbai": (19.0760, 72.8777, "Mumbai, India"),
    "bombay": (19.0760, 72.8777, "Mumbai, India"),
    "navi mumbai": (19.0330, 73.0297, "Navi Mumbai, India"),
    "kharghar": (19.0473, 73.0699, "Kharghar, Navi Mumbai, India"),
    "thane": (19.2183, 72.9781, "Thane, India"),
    "pune": (18.5204, 73.8567, "Pune, India"),
    "pimpri-chinchwad": (18.6298, 73.7997, "Pimpri-Chinchwad, India"),
    "new delhi": (28.6139, 77.2090, "New Delhi, India"),
    "delhi": (28.6139, 77.2090, "New Delhi, India"),
    "delhi ncr": (28.5900, 77.2200, "Delhi NCR, India"),
    "ncr": (28.5900, 77.2200, "Delhi NCR, India"),
    "gurugram": (28.4595, 77.0266, "Gurugram, India"),
    "gurgaon": (28.4595, 77.0266, "Gurugram, India"),
    "noida": (28.5355, 77.3910, "Noida, India"),
    "greater noida": (28.4744, 77.5040, "Greater Noida, India"),
    "faridabad": (28.4089, 77.3178, "Faridabad, India"),
    "ghaziabad": (28.6692, 77.4538, "Ghaziabad, India"),
    "kolkata": (22.5726, 88.3639, "Kolkata, India"),
    "calcutta": (22.5726, 88.3639, "Kolkata, India"),
    "howrah": (22.5958, 88.2636, "Howrah, India"),
    "coimbatore": (11.0168, 76.9558, "Coimbatore, India"),
    "madurai": (9.9252, 78.1198, "Madurai, India"),
    "tiruchirappalli": (10.7905, 78.7047, "Tiruchirappalli, India"),
    "trichy": (10.7905, 78.7047, "Tiruchirappalli, India"),
    "salem": (11.6643, 78.1460, "Salem, India"),
    "erode": (11.3410, 77.7172, "Erode, India"),
    "vellore": (12.9165, 79.1325, "Vellore, India"),
    "thanjavur": (10.7870, 79.1378, "Thanjavur, India"),
    "tirunelveli": (8.7139, 77.7567, "Tirunelveli, India"),
    "karur": (10.9601, 78.0766, "Karur, India"),
    "namakkal": (11.2189, 78.1674, "Namakkal, India"),
    "kanyakumari": (8.0883, 77.5385, "Kanyakumari, India"),
    "kanchipuram": (12.8342, 79.7036, "Kanchipuram, India"),
    "chengalpattu": (12.6819, 79.9888, "Chengalpattu, India"),
    "srm": (12.8231, 80.0444, "Kattankulathur, Chennai, India"),
    "kattankulathur": (12.8231, 80.0444, "Kattankulathur, Chennai, India"),
    "puducherry": (11.9416, 79.8083, "Puducherry, India"),
    "pondicherry": (11.9416, 79.8083, "Puducherry, India"),
    "kochi": (9.9312, 76.2673, "Kochi, India"),
    "cochin": (9.9312, 76.2673, "Kochi, India"),
    "ernakulam": (9.9816, 76.2999, "Ernakulam, India"),
    "thiruvananthapuram": (8.5241, 76.9366, "Thiruvananthapuram, India"),
    "trivandrum": (8.5241, 76.9366, "Thiruvananthapuram, India"),
    "kozhikode": (11.2588, 75.7804, "Kozhikode, India"),
    "calicut": (11.2588, 75.7804, "Kozhikode, India"),
    "thrissur": (10.5276, 76.2144, "Thrissur, India"),
    "palakkad": (10.7867, 76.6548, "Palakkad, India"),
    "kottayam": (9.5916, 76.5222, "Kottayam, India"),
    "mysuru": (12.2958, 76.6394, "Mysuru, India"),
    "mysore": (12.2958, 76.6394, "Mysuru, India"),
    "mangaluru": (12.9141, 74.8560, "Mangaluru, India"),
    "mangalore": (12.9141, 74.8560, "Mangaluru, India"),
    "manipal": (13.3525, 74.7928, "Manipal, India"),
    "hubballi": (15.3647, 75.1240, "Hubballi, India"),
    "hubli": (15.3647, 75.1240, "Hubballi, India"),
    "dharwad": (15.4589, 75.0078, "Dharwad, India"),
    "belagavi": (15.8497, 74.4977, "Belagavi, India"),
    "belgaum": (15.8497, 74.4977, "Belagavi, India"),
    "surathkal": (13.0108, 74.7943, "Surathkal, India"),
    "ahmedabad": (23.0225, 72.5714, "Ahmedabad, India"),
    "gandhinagar": (23.2156, 72.6369, "Gandhinagar, India"),
    "surat": (21.1702, 72.8311, "Surat, India"),
    "vadodara": (22.3072, 73.1812, "Vadodara, India"),
    "baroda": (22.3072, 73.1812, "Vadodara, India"),
    "rajkot": (22.3039, 70.8022, "Rajkot, India"),
    "jaipur": (26.9124, 75.7873, "Jaipur, India"),
    "jodhpur": (26.2389, 73.0243, "Jodhpur, India"),
    "udaipur": (24.5854, 73.7125, "Udaipur, India"),
    "kota": (25.2138, 75.8648, "Kota, India"),
    "pilani": (28.3670, 75.6030, "Pilani, India"),
    "ajmer": (26.4499, 74.6399, "Ajmer, India"),
    "chandigarh": (30.7333, 76.7794, "Chandigarh, India"),
    "mohali": (30.7046, 76.7179, "Mohali, India"),
    "panchkula": (30.6942, 76.8606, "Panchkula, India"),
    "amritsar": (31.6340, 74.8723, "Amritsar, India"),
    "ludhiana": (30.9010, 75.8573, "Ludhiana, India"),
    "jalandhar": (31.3260, 75.5762, "Jalandhar, India"),
    "patiala": (30.3398, 76.3869, "Patiala, India"),
    "ropar": (30.9661, 76.5231, "Rupnagar, India"),
    "dehradun": (30.3165, 78.0322, "Dehradun, India"),
    "roorkee": (29.8543, 77.8880, "Roorkee, India"),
    "shimla": (31.1048, 77.1734, "Shimla, India"),
    "mandi": (31.7087, 76.9320, "Mandi, India"),
    "lucknow": (26.8467, 80.9462, "Lucknow, India"),
    "kanpur": (26.4499, 80.3319, "Kanpur, India"),
    "varanasi": (25.3176, 82.9739, "Varanasi, India"),
    "banaras": (25.3176, 82.9739, "Varanasi, India"),
    "prayagraj": (25.4358, 81.8463, "Prayagraj, India"),
    "allahabad": (25.4358, 81.8463, "Prayagraj, India"),
    "agra": (27.1767, 78.0081, "Agra, India"),
    "aligarh": (27.8974, 78.0880, "Aligarh, India"),
    "indore": (22.7196, 75.8577, "Indore, India"),
    "bhopal": (23.2599, 77.4126, "Bhopal, India"),
    "gwalior": (26.2183, 78.1828, "Gwalior, India"),
    "jabalpur": (23.1815, 79.9864, "Jabalpur, India"),
    "nagpur": (21.1458, 79.0882, "Nagpur, India"),
    "nashik": (19.9975, 73.7898, "Nashik, India"),
    "aurangabad": (19.8762, 75.3433, "Chhatrapati Sambhajinagar, India"),
    "kolhapur": (16.7050, 74.2433, "Kolhapur, India"),
    "goa": (15.2993, 74.1240, "Goa, India"),
    "panaji": (15.4909, 73.8278, "Panaji, Goa, India"),
    "visakhapatnam": (17.6868, 83.2185, "Visakhapatnam, India"),
    "vizag": (17.6868, 83.2185, "Visakhapatnam, India"),
    "vijayawada": (16.5062, 80.6480, "Vijayawada, India"),
    "tirupati": (13.6288, 79.4192, "Tirupati, India"),
    "guntur": (16.3067, 80.4365, "Guntur, India"),
    "amaravati": (16.5131, 80.5165, "Amaravati, India"),
    "warangal": (17.9689, 79.5941, "Warangal, India"),
    "bhubaneswar": (20.2961, 85.8245, "Bhubaneswar, India"),
    "rourkela": (22.2604, 84.8536, "Rourkela, India"),
    "cuttack": (20.4625, 85.8830, "Cuttack, India"),
    "patna": (25.5941, 85.1376, "Patna, India"),
    "ranchi": (23.3441, 85.3096, "Ranchi, India"),
    "jamshedpur": (22.8046, 86.2029, "Jamshedpur, India"),
    "dhanbad": (23.7957, 86.4304, "Dhanbad, India"),
    "kharagpur": (22.3460, 87.2320, "Kharagpur, India"),
    "durgapur": (23.5204, 87.3119, "Durgapur, India"),
    "guwahati": (26.1445, 91.7362, "Guwahati, India"),
    "shillong": (25.5788, 91.8933, "Shillong, India"),
    "raipur": (21.2514, 81.6296, "Raipur, India"),
    "bhilai": (21.1938, 81.3509, "Bhilai, India"),
    "srinagar": (34.0837, 74.7973, "Srinagar, India"),
    "jammu": (32.7266, 74.8570, "Jammu, India"),
    "sonipat": (28.9931, 77.0151, "Sonipat, India"),
    "kurukshetra": (29.9695, 76.8783, "Kurukshetra, India"),
    "meerut": (28.9845, 77.7064, "Meerut, India"),
    "mathura": (27.4924, 77.6737, "Mathura, India"),
    "phagwara": (31.2240, 75.7708, "Phagwara, India"),
    "amravati": (20.9374, 77.7796, "Amravati, India"),
    "solapur": (17.6599, 75.9064, "Solapur, India"),
    "sangli": (16.8524, 74.5815, "Sangli, India"),
    "satara": (17.6805, 74.0183, "Satara, India"),
    "dhule": (20.9042, 74.7749, "Dhule, India"),
    "jalgaon": (21.0077, 75.5626, "Jalgaon, India"),
    "lonavala": (18.7546, 73.4062, "Lonavala, India"),
    "iit bombay": (19.1334, 72.9133, "IIT Bombay, Mumbai, India"),
    "iit delhi": (28.5459, 77.1926, "IIT Delhi, New Delhi, India"),
    "iit madras": (12.9915, 80.2337, "IIT Madras, Chennai, India"),
    "iit kanpur": (26.5123, 80.2329, "IIT Kanpur, India"),
    "iit kharagpur": (22.3149, 87.3105, "IIT Kharagpur, India"),
    "iit roorkee": (29.8649, 77.8965, "IIT Roorkee, India"),
    "iit guwahati": (26.1878, 91.6916, "IIT Guwahati, India"),
    "iit hyderabad": (17.5947, 78.1230, "IIT Hyderabad, India"),
    "iit jodhpur": (26.4710, 73.1134, "IIT Jodhpur, India"),
    "iit bhu": (25.2677, 82.9913, "IIT BHU, Varanasi, India"),
    "iisc": (13.0219, 77.5671, "IISc Bengaluru, India"),
    "vit vellore": (12.9692, 79.1559, "VIT Vellore, India"),
    "vit chennai": (12.8406, 80.1534, "VIT Chennai, India"),
    "bits pilani": (28.3639, 75.5870, "BITS Pilani, India"),
    "sri eshwar college of engineering": (10.827833, 77.060981, "Sri Eshwar College of Engineering, Coimbatore, India"),
    "sece": (10.827833, 77.060981, "Sri Eshwar College of Engineering, Coimbatore, India"),
    "iit dharwad": (15.4865, 74.9347, "IIT Dharwad, India"),
    "delhi technological university": (28.7501, 77.1177, "Delhi Technological University, New Delhi, India"),
    "dtu": (28.7501, 77.1177, "Delhi Technological University, New Delhi, India"),
    "srm easwari engineering college": (13.0315, 80.1795, "SRM Easwari Engineering College, Chennai, India"),
    "easwari engineering college": (13.0315, 80.1795, "SRM Easwari Engineering College, Chennai, India"),
    "kumaraguru college of technology": (11.0778, 76.9897, "Kumaraguru College of Technology, Coimbatore, India"),
    "kpr institute of engineering and technology": (11.0764, 77.1422, "KPR Institute of Engineering and Technology, Coimbatore, India"),
    "karpagam college of engineering": (10.8801, 77.0224, "Karpagam College of Engineering, Coimbatore, India"),
    "panimalar engineering college": (13.0491, 80.0759, "Panimalar Engineering College, Chennai, India"),
    "sathyabama institute of science and technology": (12.8729, 80.2261, "Sathyabama Institute, Chennai, India"),
    "psg college of technology": (11.0247, 77.0028, "PSG College of Technology, Coimbatore, India"),
    "coimbatore institute of technology": (11.0283, 77.0273, "Coimbatore Institute of Technology, Coimbatore, India"),

    # Major Global Cities
    "singapore": (1.3521, 103.8198, "Singapore"),
    "london": (51.5072, -0.1276, "London, United Kingdom"),
    "paris": (48.8566, 2.3522, "Paris, France"),
    "berlin": (52.5200, 13.4050, "Berlin, Germany"),
    "munich": (48.1351, 11.5820, "Munich, Germany"),
    "amsterdam": (52.3676, 4.9041, "Amsterdam, Netherlands"),
    "zurich": (47.3769, 8.5417, "Zurich, Switzerland"),
    "stockholm": (59.3293, 18.0686, "Stockholm, Sweden"),
    "dublin": (53.3498, -6.2603, "Dublin, Ireland"),
    "madrid": (40.4168, -3.7038, "Madrid, Spain"),
    "barcelona": (41.3874, 2.1686, "Barcelona, Spain"),
    "rome": (41.9028, 12.4964, "Rome, Italy"),
    "milan": (45.4642, 9.1900, "Milan, Italy"),
    "vienna": (48.2082, 16.3738, "Vienna, Austria"),
    "prague": (50.0755, 14.4378, "Prague, Czech Republic"),
    "lisbon": (38.7223, -9.1393, "Lisbon, Portugal"),
    "tokyo": (35.6762, 139.6503, "Tokyo, Japan"),
    "osaka": (34.6937, 135.5023, "Osaka, Japan"),
    "seoul": (37.5665, 126.9780, "Seoul, South Korea"),
    "beijing": (39.9042, 116.4074, "Beijing, China"),
    "shanghai": (31.2304, 121.4737, "Shanghai, China"),
    "suzhou": (31.2989, 120.5853, "Suzhou, China"),
    "xiamen": (24.4798, 118.0894, "Xiamen, China"),
    "shenzhen": (22.5431, 114.0579, "Shenzhen, China"),
    "hong kong": (22.3193, 114.1694, "Hong Kong"),
    "taipei": (25.0330, 121.5654, "Taipei, Taiwan"),
    "bangkok": (13.7563, 100.5018, "Bangkok, Thailand"),
    "chiang mai": (18.7883, 98.9853, "Chiang Mai, Thailand"),
    "kuala lumpur": (3.1390, 101.6869, "Kuala Lumpur, Malaysia"),
    "jakarta": (-6.2088, 106.8456, "Jakarta, Indonesia"),
    "manila": (14.5995, 120.9842, "Manila, Philippines"),
    "ho chi minh": (10.8231, 106.6297, "Ho Chi Minh City, Vietnam"),
    "hanoi": (21.0285, 105.8542, "Hanoi, Vietnam"),
    "dubai": (25.2048, 55.2708, "Dubai, UAE"),
    "abu dhabi": (24.4539, 54.3773, "Abu Dhabi, UAE"),
    "doha": (25.2854, 51.5310, "Doha, Qatar"),
    "sydney": (-33.8688, 151.2093, "Sydney, Australia"),
    "melbourne": (-37.8136, 144.9631, "Melbourne, Australia"),
    "new york": (40.7128, -74.0060, "New York, USA"),
    "san francisco": (37.7749, -122.4194, "San Francisco, USA"),
    "los angeles": (34.0522, -118.2437, "Los Angeles, USA"),
    "seattle": (47.6062, -122.3321, "Seattle, USA"),
    "austin": (30.2672, -97.7431, "Austin, USA"),
    "boston": (42.3601, -71.0589, "Boston, USA"),
    "chicago": (41.8781, -87.6298, "Chicago, USA"),
    "toronto": (43.6532, -79.3832, "Toronto, Canada"),
    "vancouver": (49.2827, -123.1207, "Vancouver, Canada"),
    "montreal": (45.5017, -73.5673, "Montreal, Canada"),
    "lagos": (6.5244, 3.3792, "Lagos, Nigeria"),
    "nairobi": (-1.2921, 36.8219, "Nairobi, Kenya"),
    "cairo": (30.0444, 31.2357, "Cairo, Egypt"),
    "istanbul": (41.0082, 28.9784, "Istanbul, Turkey"),
    "dhaka": (23.8103, 90.4125, "Dhaka, Bangladesh"),
    "kathmandu": (27.7172, 85.3240, "Kathmandu, Nepal"),
    "sangareddi": (17.5947, 78.1230, "Sangareddy / IIT Hyderabad, India"),
    "sangareddy": (17.5947, 78.1230, "Sangareddy / IIT Hyderabad, India"),
    "mumbai suburban": (19.1136, 72.8697, "Mumbai Suburban, India"),
    "shivalik university": (30.3547, 77.8780, "Dehradun, India"),
    "dy patil institute of technology": (18.6231, 73.8161, "Pimpri, Pune, India"),
    "oxford": (51.7520, -1.2577, "Oxford, United Kingdom"),
    "san diego": (32.7157, -117.1611, "San Diego, USA"),
    "santa clara": (37.3541, -121.9552, "Santa Clara, USA"),
    "pasadena": (34.1478, -118.1445, "Pasadena, USA"),
    "phoenix": (33.4484, -112.0740, "Phoenix, USA"),
    "newcastle upon tyne": (54.9783, -1.6178, "Newcastle, United Kingdom"),
    "harbin": (45.8038, 126.5350, "Harbin, China"),
    "macau": (22.1987, 113.5439, "Macau, China"),
    "haikou": (20.0440, 110.1999, "Haikou, China"),
    "xian": (34.3416, 108.9398, "Xi'an, China"),
    "charlottesville": (38.0293, -78.4767, "Charlottesville, VA, USA"),
    "drexel university": (39.9566, -75.1899, "Philadelphia, PA, USA"),
    "philadelphia": (39.9526, -75.1652, "Philadelphia, PA, USA"),
    "wpi": (42.2746, -71.8063, "Worcester, MA, USA"),
    "worcester": (42.2626, -71.8023, "Worcester, MA, USA"),
    "uc san diego": (32.8801, -117.2340, "San Diego, CA, USA"),
    "jacobs hall": (32.8816, -117.2355, "San Diego, CA, USA"),
    "saylani": (24.8607, 67.0011, "Karachi, Pakistan"),
    "karachi": (24.8607, 67.0011, "Karachi, Pakistan"),
    "new jersey": (40.2683, -74.7779, "Ewing, NJ, USA"),
    "south plainfield": (40.5793, -74.4115, "South Plainfield, NJ, USA"),
    "pennovation": (39.9416, -75.1996, "Philadelphia, PA, USA"),
    "sheridan college": (43.5912, -79.6470, "Mississauga, Canada"),
    "mississauga": (43.5890, -79.6441, "Mississauga, Canada"),
    "georgetown": (38.9076, -77.0723, "Washington, DC, USA"),
    "washington dc": (38.9072, -77.0369, "Washington, DC, USA"),
    "washington d c": (38.9072, -77.0369, "Washington, DC, USA"),
    "waterloo": (43.4643, -80.5204, "Waterloo, Ontario, Canada"),
    "north york": (43.7615, -79.4111, "North York, Ontario, Canada"),
    "kingston": (44.2312, -76.4860, "Kingston, Ontario, Canada"),
    "oshawa": (43.8971, -78.8658, "Oshawa, Ontario, Canada"),
    "hamilton": (43.2557, -79.8711, "Hamilton, Ontario, Canada"),
    "ottawa": (45.4215, -75.6972, "Ottawa, Ontario, Canada"),
    "halifax": (44.6488, -63.5752, "Halifax, Canada"),
    "west lafayette": (40.4259, -86.9081, "West Lafayette, IN, USA"),
    "isla vista": (34.4133, -119.8610, "Isla Vista, CA, USA"),
    "santa cruz": (36.9741, -122.0308, "Santa Cruz, CA, USA"),
    "miami": (25.7617, -80.1918, "Miami, FL, USA"),
    "detroit": (42.3314, -83.0458, "Detroit, MI, USA"),
    "venice": (33.9850, -118.4695, "Venice, CA, USA"),
    "brunswick": (31.1499, -81.4915, "Brunswick, GA, USA"),
    "belo horizonte": (-19.9167, -43.9345, "Belo Horizonte, Brazil"),
    "bristol": (51.4545, -2.5879, "Bristol, United Kingdom"),
    "kaduna": (10.5105, 7.4165, "Kaduna, Nigeria"),
    "chapel hill": (35.9132, -79.0558, "Chapel Hill, NC, USA"),
    "chonburi": (13.3611, 100.9847, "Chonburi, Thailand"),
    "stuttgart": (48.7758, 9.1829, "Stuttgart, Germany"),
    "mainz": (49.9929, 8.2473, "Mainz, Germany"),
    "newport beach": (33.6189, -117.9289, "Newport Beach, CA, USA"),
    "lleida": (41.6176, 0.6200, "Lleida, Spain"),
    "vaghodia": (22.2887, 73.3636, "Waghodia / Vadodara, Gujarat, India"),
    "university of delaware": (39.6780, -75.7506, "Newark, DE, USA"),
    "kent state university": (41.1496, -81.3433, "Kent, OH, USA"),
    "rpi dcc": (42.7294, -73.6793, "Troy, NY, USA"),
    "nadi": (-17.7765, 177.4356, "Nadi, Fiji"),
    "colombo": (6.9271, 79.8612, "Colombo, Sri Lanka"),
}

# Country-level centroids used strictly as a last-resort fallback (marked precision='country')
COUNTRY_CENTROIDS: dict[str, tuple[float, float]] = {
    "india": (20.5937, 78.9629),
    "united states": (39.8283, -98.5795),
    "usa": (39.8283, -98.5795),
    "us": (39.8283, -98.5795),
    "united kingdom": (54.0, -2.5),
    "uk": (54.0, -2.5),
    "canada": (56.1304, -106.3468),
    "germany": (51.1657, 10.4515),
    "france": (46.2276, 2.2137),
    "japan": (36.2048, 138.2529),
    "china": (35.8617, 104.1954),
    "singapore": (1.3521, 103.8198),
    "australia": (-25.2744, 133.7751),
    "thailand": (15.8700, 100.9925),
    "vietnam": (14.0583, 108.2772),
    "indonesia": (-0.7893, 113.9213),
    "malaysia": (4.2105, 101.9758),
    "nigeria": (9.0820, 8.6753),
    "south korea": (35.9078, 127.7669),
    "taiwan": (23.6978, 120.9605),
    "netherlands": (52.1326, 5.2913),
    "switzerland": (46.8182, 8.2275),
    "spain": (40.4637, -3.7492),
    "italy": (41.8719, 12.5674),
    "poland": (51.9194, 19.1451),
    "brazil": (-14.2350, -51.9253),
    "uae": (23.4241, 53.8478),
    "united arab emirates": (23.4241, 53.8478),
    "montenegro": (42.7087, 19.3744),
    "portugal": (39.3999, -8.2245),
    "sweden": (60.1282, 18.6435),
    "austria": (47.5162, 14.5501),
    "belgium": (50.5039, 4.4699),
    "ireland": (53.4129, -8.2439),
    "bangladesh": (23.6850, 90.3563),
    "pakistan": (30.3753, 69.3451),
    "sri lanka": (7.8731, 80.7718),
    "nepal": (28.3949, 84.1240),
    "philippines": (12.8797, 121.7740),
    "south africa": (-30.5595, 22.9375),
    "kenya": (-0.0236, 37.9062),
    "egypt": (26.8206, 30.8025),
    "turkey": (38.9637, 35.2433),
    "greece": (39.0742, 21.8243),
    "czech republic": (49.8175, 15.4730),
    "romania": (45.9432, 24.9668),
    "norway": (60.4720, 8.4689),
    "finland": (61.9241, 25.7482),
    "denmark": (56.2639, 9.5018),
    "mexico": (23.6345, -102.5528),
    "argentina": (-38.4161, -63.6167),
    "colombia": (4.5709, -74.2973),
    "new zealand": (-40.9006, 174.8860),
    "saudi arabia": (23.8859, 45.0792),
    "israel": (31.0461, 34.8516),
}

_nominatim_lock = threading.Lock()
_last_nominatim_ts = 0.0


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute great-circle distance in kilometers between two coordinates."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2.0) ** 2
    return 2.0 * EARTH_RADIUS_KM * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def normalize_place(text: str) -> str:
    s = (text or "").lower()
    s = s.replace("u.s.a.", "usa").replace("u.s.", "usa").replace("u.k.", "uk")
    s = s.replace("'", "").replace("’", "")
    cleaned = re.sub(r"[\(\)\[\],\-/\.]+", " ", s)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def lookup_known_place(*parts: str) -> tuple[float, float, str, str] | None:
    """Match venue/city/state/country strings against the curated coordinate index."""
    # Check exact single parts first (city before state/country)
    for idx, part in enumerate(parts):
        if not part:
            continue
        norm = normalize_place(part)
        if not norm:
            continue
        if norm in KNOWN_PLACES:
            lat, lng, label = KNOWN_PLACES[norm]
            prec = "venue" if idx == 0 and ("iit" in norm or "iisc" in norm or "vit" in norm or "bits" in norm) else "city"
            return lat, lng, label, prec

    # Check substring match against longest known place names (e.g., "OJone Building, Bengaluru.")
    combined = normalize_place(" ".join(p for p in parts if p))
    if combined:
        for key in sorted(KNOWN_PLACES.keys(), key=len, reverse=True):
            if len(key) < 4:
                continue
            if re.search(rf"\b{re.escape(key)}\b", combined):
                lat, lng, label = KNOWN_PLACES[key]
                prec = "venue" if ("iit " in key or key in ("iisc", "vit vellore", "bits pilani")) else "city"
                return lat, lng, label, prec

    return None


def lookup_country_centroid(text: str) -> tuple[float, float, str] | None:
    norm = normalize_place(text)
    if not norm:
        return None
    for country in sorted(COUNTRY_CENTROIDS.keys(), key=len, reverse=True):
        if re.search(rf"\b{re.escape(country)}\b", norm):
            lat, lng = COUNTRY_CENTROIDS[country]
            return lat, lng, country.title()
    return None


_CAMPUS_KEYS = (
    "iit ", "iisc", "vit ", "bits ", "srm ", "sri eshwar", "sece",
    "delhi technological university", "dtu", "easwari engineering",
    "kumaraguru college", "kpr institute", "karpagam college",
    "panimalar engineering", "sathyabama institute", "psg college",
    "coimbatore institute of technology",
)

_INSTITUTION_RE = re.compile(
    r"\b(college|university|institute|iit|nit|iiit|bits|vit|srm|dtu|nsut|academy|school of|"
    r"campus|bhive|auditorium|convention|tech park|research park|innovation hub|hospital|"
    r"stadium|tower|building|hall|plaza|mall|office|headquarters|lab|labs|center|centre)\b",
    re.IGNORECASE,
)

_VENUE_STOPWORDS = {
    "the", "and", "for", "of", "at", "in", "on", "to", "by", "with", "from",
    "college", "university", "institute", "engineering", "technology", "technical",
    "science", "sciences", "management", "studies", "research", "education",
    "school", "department", "dept", "faculty", "centre", "center", "campus",
    "building", "block", "hall", "auditorium", "room", "floor", "sector", "road",
    "street", "marg", "nagar", "layout", "phase", "main", "cross", "near", "opp",
    "india", "usa", "us", "uk", "canada", "singapore", "germany", "france",
    "tamil", "nadu", "tamilnadu", "karnataka", "maharashtra", "telangana",
    "andhra", "pradesh", "kerala", "gujarat", "rajasthan", "punjab", "haryana",
    "uttar", "west", "bengal", "delhi", "new", "goa", "odisha", "bihar", "assam",
    "bengaluru", "bangalore", "chennai", "coimbatore", "hyderabad", "mumbai",
    "pune", "kolkata", "noida", "gurugram", "gurgaon", "jaipur", "ahmedabad",
    "kochi", "madurai", "salem", "vellore", "trichy", "tiruchirappalli",
    "greater", "navi", "south", "north", "east", "west", "central", "city",
    "autonomous", "deemed", "private", "public", "national", "international",
    "sr", "no", "pvt", "ltd", "limited", "group", "club", "chapter", "gdg",
    "acm", "ieee", "aws", "student", "builder", "builders", "collaboration",
    "exact", "venue", "tba", "online", "hybrid", "offline", "virtual",
    "organization", "organisation", "foundation", "trust", "society", "association",
    "workspace", "hub", "office", "innovation", "tech", "park", "solutions",
    "global", "summit", "fest", "hackathon", "conference",
}

_JUNK_POI_WORDS = (
    "chai ", "tea stall", "cafe ", "coffee", "canteen", "restaurant", "bakery",
    "fast food", "pizza", "burger", "biryani", "mess ", "dhaba", "bar ", "pub ",
    "atm", "parking", "bus stop", "bus stand", "metro station", "xerox", "print shop",
    "pharmacy", "medical store", "grocery", "supermarket", "salon", "spa ",
    "bank ", " bank", "branch", "ministry", "government", "govt ", "police",
    "hostel", "pg ", "lodge", "guest house", "electronics", "gate ", "hardware",
    "motors", "travels", "agency", "clinic", "b ed", "bed college", "dental",
    "nursing", "ayurved", "homeopath", "post office", "typing", "vidhyalayam",
    "city office", "med iit", "inter college",
)

_LOCALITY_TOKENS = (
    "whitefield", "hsr", "koramangala", "indiranagar", "jayanagar", "marathahalli",
    "electronic city", "hebbal", "yelahanka", "bellandur", "sarjapur", "mg road",
    "kondampatty", "kinathukadavu", "pollachi", "saravanampatti", "neelambur",
    "guindy", "adyar", "t nagar", "velachery", "tambaram", "kattankulathur",
    "porur", "anna nagar", "omr", "sholinganallur", "powai", "andheri", "bandra",
    "baner", "hinjewadi", "kothrud", "pimpri", "wakad", "gachibowli", "madhapur",
    "hitech city", "banjara hills", "jubilee hills", "rohini", "dwarka", "saket",
)

_EXTRA_REGION_NAMES = {
    "al", "ak", "az", "ar", "ca", "co", "ct", "de", "fl", "ga", "hi", "id", "il",
    "in", "ia", "ks", "ky", "la", "me", "md", "ma", "mi", "mn", "ms", "mo", "mt",
    "ne", "nv", "nh", "nj", "nm", "ny", "nc", "nd", "oh", "ok", "or", "pa", "ri",
    "sc", "sd", "tn", "tx", "ut", "vt", "va", "wa", "wv", "wi", "wy", "dc", "on",
    "qc", "bc", "ab", "mb", "sk", "ns", "nb", "ka", "mh", "dl", "up", "wb", "ts",
    "ap", "kl", "gj", "rj", "hr", "pb", "mp", "cg", "br", "jh", "od", "uk", "hp",
    "california", "texas", "florida", "new york", "pennsylvania", "ohio", "illinois",
    "georgia", "north carolina", "michigan", "new jersey", "virginia", "washington",
    "arizona", "massachusetts", "tennessee", "indiana", "maryland", "missouri",
    "wisconsin", "colorado", "minnesota", "ontario", "quebec", "british columbia",
    "alberta", "manitoba", "nova scotia", "england", "scotland", "wales",
    "bavaria", "berlin", "ile de france", "catalonia", "maharashtra", "karnataka",
    "tamil nadu", "telangana", "kerala", "gujarat", "rajasthan", "delhi", "ncr",
}


def _is_campus_key(key: str) -> bool:
    return any(ck in key for ck in _CAMPUS_KEYS)


def _clean_institution_name(text: str) -> str:
    """Extract the clean venue/college name from noisy organizer or address strings."""
    s = (text or "").strip()
    if not s:
        return ""
    # Strip parenthetical acronyms like "(SECE)", "(DTU)", "(Autonomous)"
    s = re.sub(r"\([^)]{1,32}\)", " ", s)
    # Strip "the Department of X at <College>" or "GDG on Campus <College>"
    m_at = re.search(r"\b(?:at|@)\s+([^,;]{4,})$", s, re.IGNORECASE)
    if m_at and _INSTITUTION_RE.search(m_at.group(1)):
        s = m_at.group(1)
    # Strip trailing ", Department of ..." or " - City, Country"
    s = re.sub(r",?\s*\b(?:department|dept)\s+of\b.*$", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\s+[-–—]\s+.*$", "", s)
    s = re.sub(r"^GDG\s+(?:on\s+Campus|Cloud)?\s*", "", s, flags=re.IGNORECASE)
    s = re.sub(r"^GLUG\s+", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\b(?:Exact\s+Venue\s+TBA|Venue\s+TBA|TBA|To\s+Be\s+Announced)\b", " ", s, flags=re.IGNORECASE)
    s = re.sub(r"\s+", " ", s).strip(" ,.-;:")
    return s


def _extract_venue_query(
    venue: str = "",
    organizer: str = "",
    city: str = "",
    state: str = "",
    country: str = "",
) -> str:
    """Return a clean venue/institution name worth POI-geocoding, or '' if city-only."""
    city_norm = normalize_place(city)
    state_norm = normalize_place(state)
    country_norm = normalize_place(country)
    generic_norms = {
        city_norm, state_norm, country_norm, "", "online", "virtual", "global",
        "tba", "india", "usa", "uk", "united states", "united kingdom",
        "location tba", "canada", "singapore", "germany", "france",
    }

    def _is_pure_geo(raw_text: str) -> bool:
        parts = [normalize_place(p) for p in re.split(r"[,;/]", raw_text) if p.strip()]
        if not parts:
            return True
        for p in parts:
            if not p or p.isdigit() or re.fullmatch(r"\d{5,6}", p):
                continue
            if (
                p in generic_norms
                or p in COUNTRY_CENTROIDS
                or p in _INDIAN_STATES
                or p in _EXTRA_REGION_NAMES
                or p in KNOWN_PLACES and not _is_campus_key(p)
            ):
                continue
            # Also skip single-word known city tokens at the end
            return False
        return True

    # Check venue text first — take clean leading campus/building clause when comma-separated
    if venue and not _is_pure_geo(venue):
        lead = re.split(r",", venue)[0].strip()
        v_clean = _clean_institution_name(lead if len(lead) >= 5 and _INSTITUTION_RE.search(lead) else venue)
        if v_clean and not _is_pure_geo(v_clean):
            v_norm = normalize_place(v_clean)
            if v_norm not in generic_norms and (_INSTITUTION_RE.search(v_clean) or len(v_clean) >= 4):
                # Avoid querying pure "City, State" when venue has no institution word
                if not _INSTITUTION_RE.search(v_clean):
                    if normalize_place(lead) == city_norm or lead.lower() in _EXTRA_REGION_NAMES:
                        v_clean = ""
                if v_clean:
                    return v_clean

    # Fall back to institutional organizer (e.g. Unstop/KnowAFest/GDG on Campus)
    org_clean = _clean_institution_name(organizer)
    if org_clean and _INSTITUTION_RE.search(org_clean):
        org_norm = normalize_place(org_clean)
        if org_norm not in generic_norms and len(org_clean) >= 5:
            if re.search(
                r"\b(college|university|institute|iit|nit|iiit|bits|vit|srm|dtu|nsut|academy|campus)\b",
                org_clean,
                re.IGNORECASE,
            ):
                return org_clean

    return ""


_INSTITUTION_STOPWORDS = {
    "the", "and", "for", "of", "at", "in", "on", "to", "by", "with", "from",
    "college", "university", "institute", "engineering", "technology", "technical",
    "science", "sciences", "management", "studies", "research", "education",
    "school", "department", "dept", "faculty", "centre", "center", "campus",
    "building", "block", "hall", "auditorium", "room", "floor", "sector", "road",
    "street", "marg", "nagar", "layout", "phase", "main", "cross", "near", "opp",
    "autonomous", "deemed", "private", "public", "national", "international",
    "sr", "no", "pvt", "ltd", "limited", "group", "club", "chapter", "gdg",
    "acm", "ieee", "aws", "student", "builder", "builders", "collaboration",
    "exact", "venue", "tba", "online", "hybrid", "offline", "virtual",
    "organization", "organisation", "foundation", "trust", "society", "association",
    "office", "solutions", "global", "summit", "fest", "hackathon", "conference",
    "india", "usa", "uk", "tamil", "nadu", "karnataka", "maharashtra", "telangana",
    "andhra", "pradesh", "kerala", "gujarat", "rajasthan", "punjab", "haryana",
    "uttar", "west", "bengal", "goa", "odisha", "bihar", "assam", "jordan", "nigeria",
    "tunisia", "taiwan", "korea", "south", "north", "east", "central",
}


def _distinctive_tokens(text: str) -> list[str]:
    norm = normalize_place(text)
    toks = [t for t in norm.split() if len(t) >= 2 and not t.isdigit() and t not in _INSTITUTION_STOPWORDS]
    seen: set[str] = set()
    out: list[str] = []
    for t in toks:
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out


def _is_confident_poi_match(
    venue_query: str,
    candidate_name: str,
    candidate_addr: str,
    cand_lat: float,
    cand_lng: float,
    city_coords: tuple[float, float] | None = None,
    categories: list[str] | None = None,
) -> bool:
    """Strictly verify a POI hit's OWN NAME refers to the requested venue/college."""
    q_low = normalize_place(venue_query)
    cand_name_low = normalize_place(candidate_name)
    cand_addr_low = normalize_place(candidate_addr)
    if not cand_name_low:
        return False

    # 1. Reject junk sub-POIs (tea stalls, banks, ministries, hostels, B.Ed, electronics, gates)
    for jw in _JUNK_POI_WORDS:
        jw_clean = jw.strip()
        if jw_clean and jw_clean not in q_low:
            if cand_name_low.startswith(f"{jw_clean} ") or f" {jw_clean} " in f" {cand_name_low} ":
                return False

    if categories:
        cat_blob = " ".join(c.lower() for c in categories)
        bad_cats = (
            "restaurant", "cafe", "pub", "coffee shop", "fast food", "atm",
            "parking", "pharmacy", "supermarket", "bank", "government office",
            "residential", "bus stop", "hotel", "shop", "store",
        )
        good_cats = (
            "college", "university", "school", "education", "convention",
            "office", "company", "museum", "library", "hospital", "stadium",
            "theater", "auditorium",
        )
        if not any(w in q_low for w in ("hotel", "taj", "marriott", "hyatt", "hilton", "cafe", "coffee", "club")):
            if any(bc in cat_blob for bc in bad_cats) and not any(gc in cat_blob for gc in good_cats):
                return False

    # 2. Enforce institution-class consistency when query explicitly names a college/university
    if "engineering" in q_low and ("b ed" in cand_name_low or "arts" in cand_name_low or "pharmacy" in cand_name_low or "dental" in cand_name_low or "nursing" in cand_name_low or "medical" in cand_name_low):
        return False
    if "university" in q_low and ("bank" in cand_name_low or "ministry" in cand_name_low or "hospital" in cand_name_low or "medical sciences" in cand_name_low):
        return False
    if "inter college" in q_low or q_low in ("inter", "college", "university", "institute"):
        return False
    edu_query = any(w in q_low for w in ("university", "college", "institute", "iit", "nit", "iiit", "school", "academy"))
    if edu_query:
        edu_cat = any(gc in " ".join(c.lower() for c in (categories or [])) for gc in ("college", "university", "school", "education"))
        edu_name = any(w in cand_name_low for w in ("university", "college", "institute", "school", "academy", "vidyapeeth", "vidyalaya", "polytechnic", "campus", "iit", "nit", "iiit", "bits", "vit", "srm", "dtu"))
        if not (edu_cat or edu_name):
            return False

    # 3. Check locality constraint against name+addr (e.g. Whitefield must not hit HSR Layout)
    cand_full = f"{cand_name_low} {cand_addr_low}"
    for loc in _LOCALITY_TOKENS:
        if re.search(rf"\b{re.escape(loc)}\b", q_low):
            if not re.search(rf"\b{re.escape(loc)}\b", cand_full):
                return False

    # 4. Distance sanity check against known city center (65 km covers suburban campuses)
    if city_coords is not None:
        if haversine_km(city_coords[0], city_coords[1], cand_lat, cand_lng) > 65.0:
            return False

    # 5. Match distinctive tokens strictly against the candidate's OWN NAME (never city address!)
    q_toks = _distinctive_tokens(venue_query)
    if not q_toks:
        return False
    # If query explicitly says "university"/"college"/"institute", keep city tokens like "chandigarh"
    # so "Chandigarh University" does NOT match "Panjab University"!
    cand_name_toks = set(cand_name_low.split())

    def tok_matches(t: str) -> bool:
        if t in cand_name_toks:
            return True
        if len(t) >= 5 and any(ct.startswith(t[:5]) or t.startswith(ct[:5]) for ct in cand_name_toks if len(ct) >= 5):
            return True
        return False

    matched = sum(1 for t in q_toks if tok_matches(t))
    if len(q_toks) <= 2:
        return matched == len(q_toks)
    return tok_matches(q_toks[0]) and (matched / len(q_toks)) >= 0.75


def lookup_known_campus(*parts: str) -> tuple[float, float, str] | None:
    """Match only specific college/campus entries in KNOWN_PLACES (never generic city names)."""
    combined = normalize_place(" ".join(p for p in parts if p))
    if not combined:
        return None
    for key in sorted(KNOWN_PLACES.keys(), key=len, reverse=True):
        if not _is_campus_key(key):
            continue
        if re.search(rf"\b{re.escape(key)}\b", combined):
            lat, lng, label = KNOWN_PLACES[key]
            return lat, lng, label
    return None


def _is_country_level_hit(display_name: str, lat: float, lng: float) -> bool:
    norm = normalize_place(display_name)
    if norm in COUNTRY_CENTROIDS:
        return True
    if abs(lat - 22.3511) < 0.05 and abs(lng - 78.6677) < 0.05:
        return True
    if abs(lat - 39.8283) < 0.05 and abs(lng - (-98.5795)) < 0.05:
        return True
    return False


_tomtom_lock = threading.Lock()
_last_tomtom_ts = 0.0


def _throttle_tomtom() -> None:
    global _last_tomtom_ts
    with _tomtom_lock:
        elapsed = time.monotonic() - _last_tomtom_ts
        if elapsed < 0.26:
            time.sleep(0.26 - elapsed)
        _last_tomtom_ts = time.monotonic()


def geocode_tomtom_poi(
    venue_query: str,
    city: str = "",
    state: str = "",
    country: str = "",
    city_coords: tuple[float, float] | None = None,
    conn=None,
) -> dict[str, Any] | None:
    """Resolve a specific venue/college POI via TomTom Fuzzy Search with strict validation & caching."""
    api_key = os.environ.get("TOMTOM_API_KEY", "").strip()
    vq = (venue_query or "").strip()
    if len(vq) < 3:
        return None

    # Keep TomTom query concise: clean institution name + city + country (avoids street noise)
    full_query = ", ".join(
        [vq] + [p for p in (city, country) if p and p.lower() not in vq.lower()]
    )
    cache_key = f"venue:{normalize_place(full_query or vq)}"

    if conn is not None:
        cached = get_cached_geocode(conn, cache_key)
        if cached is not None:
            if cached["latitude"] is None:
                return None
            return cached

    if not api_key:
        return None

    params: dict[str, str] = {
        "key": api_key,
        "limit": "10",
        "idxSet": "POI,PAD",
    }
    if city_coords is not None:
        params["lat"] = f"{city_coords[0]:.5f}"
        params["lon"] = f"{city_coords[1]:.5f}"
        params["radius"] = "65000"

    url = (
        f"https://api.tomtom.com/search/2/search/{urllib.parse.quote(full_query or vq)}.json?"
        + urllib.parse.urlencode(params)
    )
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "EventScout/1.0 (autonomous event discovery app)"},
    )
    _throttle_tomtom()
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return None

    results = data.get("results") or []
    best_hit: dict[str, Any] | None = None
    best_rank = -1
    for idx, top in enumerate(results):
        pos = top.get("position") or {}
        try:
            lat = float(pos["lat"])
            lng = float(pos["lon"])
        except (KeyError, ValueError, TypeError):
            continue
        poi = top.get("poi") or {}
        addr = top.get("address") or {}
        poi_name = poi.get("name") or ""
        freeform = addr.get("freeformAddress") or ""
        cats = poi.get("categories") or []
        if not poi_name:
            continue
        if _is_confident_poi_match(
            vq,
            poi_name,
            freeform,
            lat,
            lng,
            city_coords=city_coords,
            categories=cats,
        ):
            # Prefer exact education/venue category matches over generic POIs
            cat_blob = " ".join(c.lower() for c in cats)
            rank = 10 - idx
            if any(gc in cat_blob for gc in ("college", "university", "school", "education", "convention", "auditorium")):
                rank += 20
            if normalize_place(poi_name) == normalize_place(vq):
                rank += 15
            if rank > best_rank:
                best_rank = rank
                best_hit = {
                    "display_name": poi_name,
                    "latitude": lat,
                    "longitude": lng,
                    "precision": "venue",
                }

    if best_hit is not None:
        if conn is not None:
            set_cached_geocode(
                conn,
                cache_key,
                best_hit["display_name"],
                best_hit["latitude"],
                best_hit["longitude"],
                "venue",
            )
        return best_hit

    if conn is not None:
        set_cached_geocode(conn, cache_key, vq, None, None, "none")
    return None


def geocode_tomtom(query: str, conn=None) -> dict[str, Any] | None:
    """Geocode via TomTom Search API when TOMTOM_API_KEY is set, with SQLite caching."""
    api_key = os.environ.get("TOMTOM_API_KEY", "").strip()
    if not api_key:
        return None
    q = (query or "").strip()
    if len(q) < 2:
        return None
    key = normalize_place(q)

    if conn is not None:
        cached = get_cached_geocode(conn, key)
        if cached is not None:
            if cached["latitude"] is None:
                return None
            return cached

    url = (
        f"https://api.tomtom.com/search/2/geocode/{urllib.parse.quote(q)}.json?"
        + urllib.parse.urlencode({"key": api_key, "limit": "1"})
    )
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "EventScout/1.0 (autonomous event discovery app)"},
    )
    _throttle_tomtom()
    try:
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return None

    results = data.get("results") or []
    if not results:
        return None

    top = results[0]
    pos = top.get("position") or {}
    try:
        lat = float(pos["lat"])
        lng = float(pos["lon"])
    except (KeyError, ValueError, TypeError):
        return None

    addr = top.get("address") or {}
    poi_name = (top.get("poi") or {}).get("name")
    primary = poi_name or addr.get("streetName") or addr.get("municipalitySubdivision") or addr.get("municipality")
    city_part = addr.get("municipality") if addr.get("municipality") and addr.get("municipality") != primary else None
    region_part = addr.get("countrySubdivision") or addr.get("country")
    parts = [p for p in (primary, city_part or region_part) if p]
    short_display = ", ".join(parts[:2]) if len(parts) >= 2 else (addr.get("freeformAddress") or q)
    if _is_country_level_hit(short_display, lat, lng):
        precision = "country"
    elif top.get("type") in ("Point Address", "POI", "Address Range"):
        precision = "venue"
    else:
        precision = "city"

    result = {
        "display_name": short_display,
        "latitude": lat,
        "longitude": lng,
        "precision": precision,
    }
    if conn is not None:
        set_cached_geocode(conn, key, short_display, lat, lng, precision)
    return result


def geocode_nominatim(query: str, conn=None) -> dict[str, Any] | None:
    """Geocode via OpenStreetMap Nominatim with persistent SQLite caching & 1.1s rate limiting."""
    global _last_nominatim_ts
    q = (query or "").strip()
    if len(q) < 2:
        return None
    key = normalize_place(q)

    if conn is not None:
        cached = get_cached_geocode(conn, key)
        if cached is not None:
            if cached["latitude"] is None:
                return None
            return cached

    with _nominatim_lock:
        elapsed = time.monotonic() - _last_nominatim_ts
        if elapsed < 1.15:
            time.sleep(1.15 - elapsed)
        _last_nominatim_ts = time.monotonic()
        url = (
            "https://nominatim.openstreetmap.org/search?"
            + urllib.parse.urlencode({"q": q, "format": "json", "limit": "1", "addressdetails": "0"})
        )
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "EventScout/1.0 (autonomous event discovery app; local)"},
        )
        try:
            with urllib.request.urlopen(req, timeout=6) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
        except Exception:
            return None

    if not data:
        if conn is not None:
            set_cached_geocode(conn, key, q, None, None, "none")
        return None

    top = data[0]
    try:
        lat = float(top["lat"])
        lng = float(top["lon"])
    except (KeyError, ValueError, TypeError):
        return None

    display_parts = [p.strip() for p in (top.get("display_name") or q).split(",")]
    short_display = ", ".join(display_parts[:2]) if len(display_parts) >= 2 else display_parts[0]
    precision = "country" if _is_country_level_hit(short_display, lat, lng) else "city"
    result = {
        "display_name": short_display,
        "latitude": lat,
        "longitude": lng,
        "precision": precision,
    }
    if conn is not None:
        set_cached_geocode(conn, key, short_display, lat, lng, precision)
    return result


def resolve_event_coordinates(
    venue: str = "",
    city: str = "",
    state: str = "",
    country: str = "",
    raw_location: str = "",
    mode: str = "offline",
    conn=None,
    allow_remote: bool = False,
    budget: list[int] | None = None,
    organizer: str = "",
) -> tuple[float | None, float | None, str]:
    """Resolve an event's exact venue coordinates when known, else city/country fallback."""
    if mode == "online" and not city and not venue:
        return None, None, "online"

    # 1. Exact known campus/college lookup FIRST (never settle for a generic city match yet!)
    campus = lookup_known_campus(venue, organizer, raw_location)
    if campus is not None:
        return campus[0], campus[1], "venue"

    # 2. Identify city-level fallback coordinates for distance sanity checking & safe fallback
    city_fallback = lookup_known_place(city, venue, raw_location, state)
    city_coords: tuple[float, float] | None = (
        (city_fallback[0], city_fallback[1])
        if city_fallback is not None and city_fallback[3] in ("city", "venue")
        else None
    )

    # 3. Try exact venue/institution POI geocoding (cache first, then TomTom Fuzzy Search)
    venue_query = _extract_venue_query(
        venue=venue,
        organizer=organizer,
        city=city,
        state=state,
        country=country,
    )
    if venue_query:
        full_vq = ", ".join(
            [venue_query] + [p for p in (city, country) if p and p.lower() not in venue_query.lower()]
        )
        v_cache_key = f"venue:{normalize_place(full_vq or venue_query)}"
        if conn is not None:
            v_cached = get_cached_geocode(conn, v_cache_key)
            if v_cached is not None and v_cached["latitude"] is not None:
                return v_cached["latitude"], v_cached["longitude"], "venue"
        if allow_remote and os.environ.get("TOMTOM_API_KEY", "").strip():
            can_spend = (isinstance(budget, list) and budget[0] > 0) or budget is None
            if can_spend:
                if isinstance(budget, list):
                    budget[0] -= 1
                poi_hit = geocode_tomtom_poi(
                    venue_query,
                    city=city,
                    state=state,
                    country=country,
                    city_coords=city_coords,
                    conn=conn,
                )
                if poi_hit is not None:
                    return poi_hit["latitude"], poi_hit["longitude"], "venue"

    # 4. City-level match from curated dictionary
    if city_fallback is not None:
        return city_fallback[0], city_fallback[1], city_fallback[3]

    # 5. Check SQLite cache or remote geocoder for city (TomTom if key set, then Nominatim fallback)
    query_parts = [p for p in [city, state, country] if p and p.lower() not in ("online", "global", "virtual", "tba")]
    query = ", ".join(query_parts) if query_parts else raw_location
    if query and not any(tok in query.lower() for tok in ("online", "virtual", "worldwide", "anywhere")):
        norm_q = normalize_place(query)
        if conn is not None:
            cached = get_cached_geocode(conn, norm_q)
            if cached is not None and cached["latitude"] is not None:
                prec = "country" if _is_country_level_hit(cached.get("display_name", ""), cached["latitude"], cached["longitude"]) else cached["precision"]
                return cached["latitude"], cached["longitude"], prec
        if allow_remote and isinstance(budget, list) and budget[0] > 0:
            budget[0] -= 1
            remote = geocode_tomtom(query, conn=conn) or geocode_nominatim(query, conn=conn)
            if remote is not None:
                return remote["latitude"], remote["longitude"], remote["precision"]
        elif allow_remote and budget is None:
            remote = geocode_tomtom(query, conn=conn) or geocode_nominatim(query, conn=conn)
            if remote is not None:
                return remote["latitude"], remote["longitude"], remote["precision"]

    # 6. Country-level centroid fallback (clearly tagged)
    if mode != "online":
        country_match = lookup_country_centroid(" ".join(p for p in [country, raw_location] if p))
        if country_match is not None:
            return country_match[0], country_match[1], "country"

    return None, None, "online" if mode == "online" else "none"


def resolve_user_query(query: str, conn=None) -> dict[str, Any] | None:
    """Resolve a user-entered city or location query to coordinates."""
    q = (query or "").strip()
    if not q:
        return None
    # Check curated presets first
    norm = normalize_place(q)
    for preset in PRESET_CITIES:
        if normalize_place(preset["name"]) == norm:
            label = f"{preset['name']}, {preset['country']}" if preset["name"] != preset["country"] else preset["name"]
            return {
                "display_name": label,
                "latitude": preset["lat"],
                "longitude": preset["lng"],
                "precision": "city",
            }
    # Check known places index
    known = lookup_known_place(q)
    if known is not None:
        return {
            "display_name": known[2],
            "latitude": known[0],
            "longitude": known[1],
            "precision": known[3],
        }
    # Fallback to TomTom POI/geocode (if configured) then Nominatim (cached)
    remote = geocode_tomtom_poi(q, conn=conn) or geocode_tomtom(q, conn=conn) or geocode_nominatim(q, conn=conn)
    if remote is not None:
        return remote
    # Country fallback
    c = lookup_country_centroid(q)
    if c is not None:
        return {
            "display_name": c[2],
            "latitude": c[0],
            "longitude": c[1],
            "precision": "country",
        }
    return None


_COUNTRY_ALIASES: dict[str, str] = {
    "in": "India",
    "ind": "India",
    "india": "India",
    "bharat": "India",
    "us": "United States",
    "usa": "United States",
    "u s a": "United States",
    "united states": "United States",
    "united states of america": "United States",
    "uk": "United Kingdom",
    "u k": "United Kingdom",
    "gb": "United Kingdom",
    "gbr": "United Kingdom",
    "england": "United Kingdom",
    "scotland": "United Kingdom",
    "wales": "United Kingdom",
    "great britain": "United Kingdom",
    "united kingdom": "United Kingdom",
    "uae": "United Arab Emirates",
    "u a e": "United Arab Emirates",
    "united arab emirates": "United Arab Emirates",
    "sg": "Singapore",
    "singapore": "Singapore",
    "de": "Germany",
    "germany": "Germany",
    "deutschland": "Germany",
    "fr": "France",
    "france": "France",
    "ca": "Canada",
    "canada": "Canada",
    "au": "Australia",
    "australia": "Australia",
    "jp": "Japan",
    "japan": "Japan",
    "cn": "China",
    "china": "China",
    "nl": "Netherlands",
    "netherlands": "Netherlands",
    "the netherlands": "Netherlands",
    "it": "Italy",
    "italy": "Italy",
    "es": "Spain",
    "spain": "Spain",
    "ch": "Switzerland",
    "switzerland": "Switzerland",
    "kr": "South Korea",
    "korea": "South Korea",
    "republic of korea": "South Korea",
    "south korea": "South Korea",
    "se": "Sweden",
    "sweden": "Sweden",
    "pl": "Poland",
    "poland": "Poland",
    "br": "Brazil",
    "brazil": "Brazil",
    "id": "Indonesia",
    "indonesia": "Indonesia",
    "pk": "Pakistan",
    "pakistan": "Pakistan",
    "my": "Malaysia",
    "malaysia": "Malaysia",
    "vn": "Vietnam",
    "vietnam": "Vietnam",
    "th": "Thailand",
    "thailand": "Thailand",
    "ie": "Ireland",
    "ireland": "Ireland",
    "pt": "Portugal",
    "portugal": "Portugal",
    "at": "Austria",
    "austria": "Austria",
    "be": "Belgium",
    "belgium": "Belgium",
    "cz": "Czech Republic",
    "czechia": "Czech Republic",
    "czech republic": "Czech Republic",
    "fi": "Finland",
    "finland": "Finland",
    "no": "Norway",
    "norway": "Norway",
    "dk": "Denmark",
    "denmark": "Denmark",
    "tr": "Turkey",
    "turkiye": "Turkey",
    "turkey": "Turkey",
    "mx": "Mexico",
    "mexico": "Mexico",
    "tw": "Taiwan",
    "taiwan": "Taiwan",
    "hk": "Hong Kong",
    "hong kong": "Hong Kong",
    "nz": "New Zealand",
    "new zealand": "New Zealand",
}

_INDIAN_STATES = {
    "andhra pradesh", "arunachal pradesh", "assam", "bihar", "chhattisgarh",
    "delhi", "nct of delhi", "new delhi", "goa", "gujarat", "haryana",
    "himachal pradesh", "jammu and kashmir", "jharkhand", "karnataka", "kerala",
    "ladakh", "madhya pradesh", "maharashtra", "manipur", "meghalaya", "mizoram",
    "nagaland", "odisha", "orissa", "puducherry", "pondicherry", "punjab",
    "rajasthan", "sikkim", "tamil nadu", "tamilnadu", "telangana", "tripura",
    "uttar pradesh", "uttarakhand", "west bengal", "chandigarh",
}

_CITY_ALIASES: dict[str, str] = {
    "bangalore": "Bengaluru",
    "bangalore urban": "Bengaluru",
    "bengaluru": "Bengaluru",
    "bombay": "Mumbai",
    "madras": "Chennai",
    "calcutta": "Kolkata",
    "delhi": "New Delhi",
    "new delhi": "New Delhi",
    "gurgaon": "Gurugram",
    "trivandrum": "Thiruvananthapuram",
    "cochin": "Kochi",
    "trichy": "Tiruchirappalli",
    "mysore": "Mysuru",
    "mangalore": "Mangaluru",
    "calicut": "Kozhikode",
    "pondicherry": "Puducherry",
    "baroda": "Vadodara",
    "poona": "Pune",
    "vizag": "Visakhapatnam",
    "benares": "Varanasi",
    "san fran": "San Francisco",
    "sf": "San Francisco",
    "nyc": "New York",
}


def canonicalize_city(city: str) -> str:
    """Normalize common metro aliases (e.g. Bangalore->Bengaluru, Delhi->New Delhi)."""
    raw = (city or "").strip()
    if not raw:
        return ""
    key = normalize_place(raw)
    if key in _CITY_ALIASES:
        return _CITY_ALIASES[key]
    return raw


def canonicalize_country(
    country: str = "",
    state: str = "",
    city: str = "",
    raw_location: str = "",
) -> str:
    """Normalize country names and backfill missing countries from state/city/KNOWN_PLACES."""
    raw = (country or "").strip().strip(".,; ")
    if raw:
        norm = re.sub(r"\s+", " ", re.sub(r"[.\-]+", " ", raw.lower())).strip()
        if norm in _COUNTRY_ALIASES:
            return _COUNTRY_ALIASES[norm]
        return raw

    # Infer India from Indian state names
    if state and normalize_place(state) in _INDIAN_STATES:
        return "India"

    # Infer from trailing token in raw_location (e.g. "Bengaluru, India" or "Boston, USA")
    if raw_location:
        parts = [p.strip() for p in re.split(r"[,;/]", raw_location) if p.strip()]
        if parts:
            last_norm = normalize_place(parts[-1])
            if last_norm in _COUNTRY_ALIASES:
                return _COUNTRY_ALIASES[last_norm]
            if last_norm in _INDIAN_STATES:
                return "India"

    # Infer from KNOWN_PLACES dictionary match
    for candidate in (city, raw_location):
        if not candidate:
            continue
        match = lookup_known_place(candidate)
        if match is not None and "," in match[2]:
            tail = normalize_place(match[2].split(",")[-1])
            if tail in _COUNTRY_ALIASES:
                return _COUNTRY_ALIASES[tail]
            return match[2].split(",")[-1].strip()

    return ""

