// Everything the review says.
type Crop = readonly [x: number, y: number, w: number, h: number];
type Found = { title: string; what: string; fix: string; shots: { name: string; alt: string; crop: Crop; rings?: Crop[] }[] };

export const SCREENS = [
  {
    id: "trip", shot: "trip", name: "Trip page", intro: "You open this first, so it should say what's next and look like the trip.",
    today: ["phone: 2.6 screens of lists.", "Places and days show much the same thing twice.", "The cover is cropped without looking at its shape."],
    a: ["The next photo is on the button. What's left after it is listed below, and ticked off.", "Places and days become one list, with rows of photos.", "The rarely used links move under More."],
    b: ["phone: Each place is a band in the color of its own photos.", "mac: The whole trip is on one screen, with a column for each place in the color of its photos.", "The strip shows each photo's own color. Height still says what you chose."],
    cost: "In B the strip no longer uses green, yellow and red for the choices.",
  },
  {
    id: "sort", shot: "sort", name: "Sort", intro: "Try it: swipe or drag the photo, press the buttons, or use the arrow keys and Z.",
    today: ["phone: Undo is in the top corner, 758 px above the choices.", "mac: The choices below the photo take room from it.", "The four choices look the same until you've read them."],
    a: ["Undo is the first button of the bar.", "Alex's choice is a small A on the button Alex pressed, not one more label.", "mac: The choices are at the side, so a wide photo shows 38% larger."],
    b: ["Each choice sits where its swipe or arrow key goes: No left, Album right, Share up, Not sure down.", "phone: No and Album are 2.6 times as large as today, and Undo is just above No.", "phone: A tall photo still fills the screen.", "mac: A choice fills with its color when you point at it, so no bright color sits next to the photo."],
    cost: "In B a wide photo has a plain color around it, not a blurred copy. On the Mac it's 8% larger than today, against 38% in A.",
  },
  {
    id: "grid", shot: "grid", name: "Grid", intro: "Try the choices at the bottom. Each one filters the photos.",
    today: ["phone: Controls take 37% of the screen: 180 px above the photos and 134 px below, where two bars are stacked.", "mac: Choices, filters and places are in three different spots."],
    a: ["phone: One bar at the bottom. The way around opens from the round button.", "phone: Photos go to the edges.", "Choices are marked in their color.", "mac: A list at the side filters by place or choice in one press."],
    b: ["Photos show whole, in their own shape, so you can judge them here.", "The bar at the bottom is also the count: the widest part is what you chose most.", "The place stays at the top in its color while you scroll."],
    cost: "In both, the size buttons move into the filters. In B the phone's grid has no tabs, so you go back to the trip to get to Finish or Similar.",
  },
  {
    id: "finish", shot: "finish", name: "Finish", intro: "Press the white button and follow it through. The numbers are made up.",
    today: ["The end of the whole trip has no photos on it, and no text larger than 16 px.", "Folders, Google Photos, disk space and the camera are one long page."],
    a: ["It starts with the photos you're keeping.", "Three steps, one at a time. Each shows its progress where you pressed.", "Dividing the album, which the album agent is building, is part of step 1."],
    b: ["The same three steps, in the trip's colors. Each turns green when it's done.", "The number of photos you keep is the largest thing on the page."],
    cost: "In both, the longer explanations are one press away instead of always open. The three confirmations before deleting from a camera stay as they are.",
  },
] as const;

export const FOUND: Found[] = [
  {
    title: "Progress bars never show. This is a bug",
    what: "Adding photos, finishing, uploading and finding people should all show a bar. It's there but invisible, because a style that hides empty parts of the page also hides the bars. You only see numbers change.",
    fix: "One line in globals.css. It doesn't depend on the design, so it can go in now.",
    shots: [{ name: "add-running.phone", alt: "Adding photos, with a number and no bar", crop: [0, 64, 390, 150], rings: [[14, 82, 362, 34]] }],
  },
  {
    title: "Once everything is sorted, the main button isn't the next step",
    what: "It says Look through your choices, also after the trip is finished. Finish is a row 1,468 px down the page, or the last tab.",
    fix: "One button that's always the next step: sort, then what you weren't sure about, then finish, then upload.",
    shots: [{ name: "trip-sorted.phone", alt: "The trip page with everything sorted", crop: [0, 370, 390, 220], rings: [[14, 498, 362, 66]] }],
  },
  {
    title: "Undo is out of your thumb's reach",
    what: "You need it while swiping quickly, and it's the furthest button from your thumb. Turning and downloading have the good place just above the choices.",
    fix: "Put Undo beside the choices and Filters in the top corner. The photo you open from the grid already has Undo in its bar.",
    shots: [{ name: "sort.phone", alt: "Sort, with Undo in the top right corner and the choices at the bottom", crop: [0, 0, 390, 844], rings: [[326, 6, 60, 60], [8, 752, 374, 84]] }],
  },
  {
    title: "Finishing feels like a form",
    what: "This is the reward for all the sorting. It's 1.5 to 2.1 phone screens of small text, without one photo. After pressing Finish trip, the same explanation stays on screen.",
    fix: "Start with the photos you're keeping, then three steps with one button at a time.",
    shots: [{ name: "finish-google-upload.phone", alt: "The finish page after finishing, all text", crop: [0, 0, 390, 640] }],
  },
  {
    title: "The cover can crop a photo badly",
    what: "On the Mac the cover shows only 26% of a tall photo. With this trip the app picks a portrait, and you get a chin.",
    fix: "Pick a wide photo for the Mac and a tall one for the phone, and keep faces in view. The app already knows where they are.",
    shots: [{ name: "trip.mac", alt: "The trip page on a Mac, with a cover that shows a chin", crop: [0, 0, 1440, 900] }],
  },
  {
    title: "The loupe doesn't say how to keep a shot",
    what: "The round pictures are the Keep buttons, but nothing says so. The only words are on a gray button that can't be pressed yet. This is how similar shots open on a new device.",
    fix: "Write Keep under each round picture, and have the button say Tap the ones to keep.",
    shots: [{ name: "similar-loupe.phone", alt: "Similar shots with the loupe", crop: [0, 500, 390, 344], rings: [[36, 580, 318, 132]] }],
  },
  {
    title: "The trip page says the same thing twice",
    what: "Places and days are two lists with the same strips and the same counts left. Below them come four links, five review lists and a setting.",
    fix: "One list of places. Days only show where a place has several, or before places are named. The rest goes under More.",
    shots: [{ name: "trip.phone.full", alt: "The whole trip page, much longer than a phone", crop: [0, 640, 390, 900] }],
  },
  {
    title: "The first lesson is covered by other controls",
    what: "The first time someone sorts, Alex's choice sits on top of the word Down. It also shows what Alex chose before the first swipe.",
    fix: "Hide those labels until the lesson is closed.",
    shots: [{ name: "sort-first.phone", alt: "The swiping lesson, with a label over it", crop: [60, 620, 270, 150], rings: [[138, 650, 110, 100]] }],
  },
  {
    title: "The end of sorting is an empty black screen",
    what: "After hundreds of choices you get a line of text and three buttons. The four choices stay at the bottom, gray, and do nothing.",
    fix: "Show some of the photos you kept, take the choices away, and put the next step where they were.",
    shots: [{ name: "sort-end.phone", alt: "All sorted, on an empty screen", crop: [0, 240, 390, 604], rings: [[8, 752, 374, 84]] }],
  },
  {
    title: "The list of trips doesn't say how far you are",
    what: "It says 336 items, but not that 149 are left. You have to open a trip to find out.",
    fix: "Say 149 left on the cover, and put the trips that aren't done first. The Mac has to send that count with the list.",
    shots: [{ name: "trips.phone", alt: "The list of trips", crop: [0, 0, 390, 372], rings: [[288, 324, 94, 34]] }],
  },
  {
    title: "Page titles come in three styles",
    what: "A glass pill in Grid and Finish, 28 px in Parts and People, and 16 px in Similar and Compare. It makes the app feel assembled from parts.",
    fix: "One header for every page, whichever direction you choose.",
    shots: [
      { name: "grid.phone", alt: "The top of the grid", crop: [0, 0, 390, 72] },
      { name: "parts.phone", alt: "The top of parts", crop: [0, 4, 390, 72] },
      { name: "compare.phone", alt: "The top of compare", crop: [0, 0, 390, 52] },
    ],
  },
];

const RULES = [
  ["The interface stays neutral, and the photos carry the color", "Backgrounds take a dark color from the photo or the place", "You recognize a place in the trip, in the grid and while finishing. No two trips look the same."],
  ["Controls over photos are glass", "They're solid", "Labels on the choices reach 9:1 or more in contrast, against 4.36:1 over a white photo today. Nothing has to be blurred while you swipe."],
  ["A choice is filled with its color only once it's made", "The four choices always have their color. Choosing one dims the others", "You find No and Album without reading."],
  ["The strip shows choices by color and height", "Height shows the choice, and color is the photo's own", "The strip becomes a small picture of the trip. You lose seeing the choices by color in it."],
];

const frame = (dir: "A" | "B", s: (typeof SCREENS)[number], device: string) => `<div class="frame" data-dir="${dir}" data-screen="${s.id}" data-device="${device}" data-only="${device}"></div>`;
/** What only goes for one size starts with its name. */
const list = (items: readonly string[]) => `<ul>${items.map((i) => { const [, only, text] = /^(phone|mac): (.*)$/.exec(i) ?? [, "", i]; return `<li ${only && `data-only="${only}"`}>${text}</li>`; }).join("")}</ul>`;
const both = (f: (d: string) => string) => ["phone", "mac"].map(f).join("");

export const page = (before: Record<string, string>, evidence: string[]) => `<body data-device="phone">
<header class="read">
  <h1>Choose B: the trip in its own colors</h1>
  <p class="lead">I went through every screen of Trip Sorter on a phone and a Mac, then built two new directions you can try below. Nothing in the app has changed yet.</p>
  <ul class="points">
    <li><b>B, the braver one, is my pick.</b> The app takes its colors from your photos, so it looks like your trip. The choices sit where you swipe and are much easier to hit. On the Mac you see the whole trip at once.</li>
    <li><b>A develops today's look.</b> Same dark screens and glass, with larger photos and a clear next step. It fixes most of the same problems, breaks none of your design rules and is less work.</li>
    <li><b>B costs more.</b> It changes four rules about looks, and the Mac has to work out a color for each photo once. If a photo should look as large as possible on the Mac, A's Sort does that better. You can have B with that one screen from A.</li>
    <li><b>Fix one thing whatever you choose:</b> the progress bars are invisible because of a small bug. It's number 1 in the list.</li>
  </ul>
  <p style="margin-top:24px"><b>What I need from you:</b> answer A, B, or B with A's Sort on the Mac. Then I'll plan it with the other agents' work, because they're changing some of the same pages.</p>
</header>
<div class="bar"><div class="wide"><div class="switch" role="group" aria-label="Show on"><button data-switch="phone" aria-pressed="true">Phone</button><button data-switch="mac" aria-pressed="false">Mac</button></div><p>A and B work. Swipe, press and scroll in them. Open one to see it at full size.</p></div></div>
<main>
${SCREENS.map(
  (s) => `<section class="screen" id="${s.id}"><div class="wide"><h2>${s.name}</h2><p class="quiet">${s.intro}</p><div class="three">
    <figure><figcaption>Today</figcaption>${both((d) => `<div class="frame" data-device="${d}" data-only="${d}"><img src="${before[`${s.shot}.${d}`]}" alt="${s.name} today"></div>`)}${list(s.today)}</figure>
    <figure><figcaption>A, today's look, clearer ${both((d) => `<button data-only="${d}" data-open="A ${s.id} ${d}" data-name="${s.name}">Open</button>`)}</figcaption>${both((d) => frame("A", s, d))}${list(s.a)}</figure>
    <figure><figcaption>B, the trip in its own colors ${both((d) => `<button data-only="${d}" data-open="B ${s.id} ${d}" data-name="${s.name}">Open</button>`)}</figcaption>${both((d) => frame("B", s, d))}${list(s.b)}</figure>
  </div><p class="quiet small" style="margin-top:20px">${s.cost}</p></div></section>`,
).join("")}
<section><div class="read"><h2>The rules B changes</h2><p>All four are in the Design section of AGENTS.md. Names of places and large numbers would also use Avenir Next Condensed, which iPhones and Macs already have. A changes none of this.</p></div>
  <div class="wide" style="max-width:1100px"><ul class="rules">${RULES.map(([a, b, c]) => `<li><span><strong>Today</strong>${a}</span><span><strong>In B</strong>${b}</span><span><strong>What it buys</strong>${c}</span></li>`).join("")}</ul></div></section>
<section><div class="read"><h2>What to fix, most important first</h2><p class="quiet">The mockups show an answer to numbers 2, 3, 4, 5 and 7. The others are small and can go into either direction.</p></div>
  <div class="wide" style="max-width:1100px"><ol class="found">${FOUND.map((f, i) => `<li><div><h3 style="display:inline">${f.title}</h3><p>${f.what}</p><p><b>Fix:</b> ${f.fix}</p></div><div>${evidence[i]}</div></li>`).join("")}</ol></div></section>
<section><div class="read"><h2>What already works</h2>
  <ul class="points"><li>Every button you use while sorting is at least 48 px. The only small ones are links inside sentences, about 18 px tall, and Part when you select photos in the grid, which is 30 px wide.</li><li>Contrast is above your 4.5:1 limit on all 12 pages I measured, with one exception. No, Not sure, Share and Album in Sort are 4.36:1 over a pure white photo, because they're off-white. Making them white gives 4.75:1. The lowest in the mockups is 4.75:1 in A and 6.1:1 in B.</li><li>Error messages are clear: they say what happened and offer another try.</li><li>Swiping, the photo filling the screen, and undo bringing a photo back the way it left. Both directions keep all three.</li></ul></div></section>
<section><div class="read"><h2>How I checked, and what I couldn't</h2>
  <p>I took pictures of about 60 screens and states on both sizes, including empty, loading, error and first visit. The trip, the places and the people are made up and drawn by a program. I never opened your photos or your running app.</p>
  <p>I haven't tried the mockups on a real iPhone, and I haven't seen B with real photos. Gray or foggy photos will give quieter colors. The mockups cover four screens. Similar, Compare, People and the new map would follow the direction you choose, and the map fits at the top of the places in both.</p></div></section>
</main>
<footer class="read"></footer>
<dialog aria-label="Mockup"><div><header><h2 style="font-size:17px;line-height:24px;letter-spacing:0"></h2><button>Close</button></header><div class="room"></div></div></dialog>`;
