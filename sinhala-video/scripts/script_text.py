"""The narration script, exactly as voiced, plus English translations.

Used to generate the .srt captions (timings are interpolated inside each
narration clip by character count) and the human-readable script sheet.
"""

from __future__ import annotations

VOICE_LINES: dict[str, dict] = {
    "01-intro.mp3": {
        "label": "හැඳින්වීම · Intro",
        "si": (
            "ආයුබෝවන්! අද අපි කතා කරන්නේ Honda CB600F Hornet එක ගැන. "
            "600cc naked bike කියන්නේ මෝටර් සයිකල් ලෝකේ තියෙන ලස්සනම කොටසක්. "
            "ලංකාවේ ගොඩක් අයගේ හිත් ගත්ත bike එකක් තමයි මේක. "
            "අද අපි බලමු මේකේ specs මොකක්ද, sound එක කොහොමද, ride එක කොහොමද කියලා. "
            "ඒ වගේම හොඳ, නරක දෙකම කියන්න යනවා. අවංක review එකක්. "
            "raw, real, honest, no BS. පටන් ගමු!"
        ),
        "en": (
            "Hello! Today we're talking about the Honda CB600F Hornet. The 600cc naked "
            "class is one of the sweetest corners of motorcycling, and this is a bike "
            "that won a lot of hearts in Sri Lanka. We'll look at the specs, the sound "
            "and how it rides — and I'll give you the good and the bad. An honest "
            "review: raw, real, honest, no BS. Let's go!"
        ),
    },
    "02-engine.mp3": {
        "label": "එන්ජිම සහ ස්පෙක්ස් · Engine & specs",
        "si": (
            "මේකේ හදවත තමයි 599cc liquid cooled inline four engine එක. "
            "මේක CBR600RR එකෙන් අරගෙන street එකට tune කරපු එන්ජිමක්. "
            "102 horsepower, 12,000 rpm එකේදී. Torque එක 63.5 newton meters, 10,500 rpm එකේදී. "
            "Inline four engine එකක උපරිම බලය එන්නේ උඩම තමයි, ඒත් Hornet එකේ mid range එක ඇත්තටම ප්‍රායෝගිකයි. "
            "0 සිට 100 යන්නේ තත්පර 3.5කින්. Top speed එක පැයට කිලෝමීටර් 230 වගේ. "
            "බර dry 173 කිලෝ, wet 198 කිලෝ. Seat height එක 800 මිලිමීටර්, ගොඩක් අයට පහසුවෙන් පය ගහන්න පුළුවන්. "
            "Tank එක ලීටර් 19ක්. ඉස්සරහ 296 මිලිමීටර් double disc, upside down fork එකක්. "
            "Frame එක aluminium mono backbone. මේක තමයි මේ bike එකේ ලස්සනම engineering කොටස."
        ),
        "en": (
            "Its heart is a 599cc liquid-cooled inline-four, the CBR600RR engine retuned "
            "for the street: 102 hp at 12,000 rpm and 63.5 Nm at 10,500 rpm. An inline-four "
            "makes its peak power right at the top, but the Hornet's mid-range is genuinely "
            "usable. 0-100 km/h takes about 3.5 seconds and top speed is around 230 km/h. "
            "It weighs 173 kg dry, 198 kg wet, with an 800 mm seat height that most riders "
            "can flat-foot. The tank holds 19 litres, the front runs 296 mm twin discs and "
            "an upside-down fork, and the frame is an aluminium mono-backbone — the prettiest "
            "piece of engineering on the bike."
        ),
    },
    "03-sound-a.mp3": {
        "label": "සවුන්ඩ් එක · Sound",
        "si": (
            "දැන් අපි bike එක start කරලා sound එක අහමු. "
            "Cold start එකෙන් පස්සේ idle එක 1,200 rpm වගේ. "
            "ඇත්ත කියන්න ඕන, stock exhaust එක loud pipe එකක් නෙමෙයි, ඒත් හොඳට ඇහෙනවා. "
            "දැන් පොඩ්ඩක් rev කරලා බලමු."
        ),
        "en": (
            "Now let's start it and listen. After a cold start the idle sits around "
            "1,200 rpm. Honestly, the stock exhaust is no loud pipe, but you hear it "
            "clearly. Now let's give it a rev."
        ),
    },
    "04-sound-b.mp3": {
        "label": "11,000 rpm · The scream",
        "si": (
            "අහන්නද? 10,000 rpm එකේදී inline four එකේ ඒ scream එක. "
            "මේක තමයි මේ bike එකේ ලොකුම fun factor එක. "
            "ඒක නිසාම ගොඩක් අය මේක ගන්නවා."
        ),
        "en": (
            "Hear that? That inline-four scream at 10,000 rpm. That is the biggest "
            "fun factor on this bike — and exactly why so many people buy it."
        ),
    },
    "05-ride.mp3": {
        "label": "රයිඩ් එක · Ride experience",
        "si": (
            "දැන් ride එක ගැන කතා කරමු. Handlebar ටිකක් උස, seating position එක upright. "
            "ඒ නිසා city traffic එකේ ගමන් කරන්න ලේසියි. Steering එක light, bike එක කිලෝ 200ක් වුණත් ඒ බර දැනෙන්නේ නෑ. "
            "Corner එකකට ඇතුල් වෙද්දී front end එක confidence දෙනවා. "
            "ඒත් ඇත්ත කියන්න ඕන, fork එක comfort එකට tune කරලා තියෙන්නේ. ඒ නිසා hard braking එකේදී ටිකක් dive වෙනවා. "
            "Brake එකේ bite එක ටිකක් මෘදු, ඒත් predictable. "
            "නගරෙ ඇතුළේ යන්න, ටිකක් දුර යන්න, මේක හොඳ partner එකක්. "
            "ඒත් highway එකේ 120ට උඩ යද්දී wind protection නෑ, ඒ නිසා ටිකක් වෙහෙසකරයි. "
            "Seat එක ටිකක් hard, ඒත් පැයක් දෙකක් යන්න පුළුවන්."
        ),
        "en": (
            "Now the ride. The bars sit fairly high and the seating position is upright, so "
            "city traffic is easy. Steering is light — it may weigh 200 kg, but you never "
            "feel it. The front end gives confidence turning in. The honest caveat: the fork "
            "is tuned for comfort, so it dives a little under hard braking, and brake bite is "
            "soft but predictable. In town and on shorter runs this is a great partner. Above "
            "120 km/h on the highway there's no wind protection, which gets tiring. The seat "
            "is a bit hard, but an hour or two is fine."
        ),
    },
    "06-pros.mp3": {
        "label": "හොඳ දේවල් · Pros",
        "si": (
            "දැන් හොඳ, නරක. මුලින්ම හොඳ දේවල්. Power එක. 102 horsepower ඇත්තටම දැනෙනවා. "
            "Look එක. Naked bike එකකට තියෙන්න ඕන proportions හරියටම තියෙනවා. "
            "Handling එක. Light, playful, හැබැයි බය නැතුව පදින්න පුළුවන්. "
            "Reliability එක. Honda inline four එකක්, හොඳට maintain කරනවා නම් දුර යනවා. "
            "සහ sound එක. Inline four එකේ ඒ scream එක වෙනම ලෝකයක්."
        ),
        "en": (
            "The good and the bad. First, the good: the power — 102 hp you can really feel. "
            "The look — exactly the proportions a naked bike should have. The handling — light "
            "and playful, yet never scary. The reliability — a Honda inline-four goes a long "
            "way if you maintain it. And the sound — that inline-four scream is another world."
        ),
    },
    "07-cons.mp3": {
        "label": "අඩුපාඩු · Cons",
        "si": (
            "දැන් අඩු දේවල්. Fuel consumption. නගරෙ ඇතුළේ ලීටර් එකකට කිලෝමීටර් 10 සිට 13 වගේ. "
            "Aggressive riding එකේදී ඊට අඩු. Maintenance වියදම. Inline four එකකට තෙල් ලීටර් 4ක් විතර, spark plug 4ක්, valve clearance. "
            "ඒ වියදම 250cc එකකට වඩා ගොඩක් වැඩියි. Spare parts සොයා ගැනීම ලංකාවේ ටිකක් අමාරු. "
            "Wind protection නෑ. Fork එක soft. ඒවා තමයි අඩුපාඩු."
        ),
        "en": (
            "The downsides. Fuel: about 10-13 km/L around town, less when you ride hard. "
            "Maintenance: an inline-four takes around 4 litres of oil, four spark plugs, "
            "valve clearances — noticeably more than a 250cc. Sourcing spares in Sri Lanka is "
            "a bit of a hunt. No wind protection. A soft fork. Those are the weak points."
        ),
    },
    "08-verdict.mp3": {
        "label": "තීරණය · Verdict",
        "si": (
            "අවසාන වශයෙන්, මේක ගන්න වටිනවාද? "
            "ඔයා 600cc naked bike එකක් හොයනවා නම්, sound එකට සහ power එකට ආස නම්, daily ride එකට bike එකක් ඕන නම්, ඔව්, වටිනවා. "
            "ඒත් ඔයා fuel economy එක ගැන හිතනවා නම්, නැත්නම් දුර ගමන් යනවා නම්, හිතලා තීරණයක් ගන්න. "
            "මගේ rating එක 10න් 8. ඔයාගේ අදහස comment එකක් විදිහට දාන්න. "
            "තව මේ වගේ reviews ඕන නම් subscribe කරලා bell icon එක ඔබන්න. "
            "බලන්න ආවට ගොඩක් ස්තූතියි. Ride safe!"
        ),
        "en": (
            "So, is it worth buying? If you want a 600cc naked, if you love the sound and the "
            "power, if you need a daily ride — yes, it's worth it. But if fuel economy matters, "
            "or you do long distance, think it through. My rating: 8 out of 10. Drop your take "
            "in the comments. If you want more reviews like this, subscribe and hit the bell. "
            "Thanks for watching. Ride safe!"
        ),
    },
}
