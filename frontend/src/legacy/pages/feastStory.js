// Campus Wide Good Samaritan Feast · Thanksgiving Day 2026 · photos in the order labeled in the event folder.
const img = (n) => `/impact/feast/${String(n).padStart(2, "0")}.webp`;

export const FEAST_CHAPTERS = [
  {
    n: "I", title: "The Doors Open",
    intro: "Thanksgiving morning at The House of Blues. Before anyone ate, there was a welcome.",
    photos: [
      [1, "Thanksgiving morning. The courtyard at The House of Blues is quiet, the bricks still wet from the autumn rain, and the doors are about to open for everyone."],
      [2, "Fall leaves on every branch. Before a single plate was served, the place already felt like a welcome."],
      [3, "The way in. For many of our residents, this was the first holiday in years with somewhere to be and someone expecting them."],
      [4, "Diane Smith at the top of the stairs, ready to greet. Hospitality starts with someone waiting to say your name."],
      [5, "Diane, keeping watch over the entrance. The first friendly face of the day."],
      [6, "The porch fills up. Staff, residents, partners and neighbors: one crowd, no lines between them."],
      [7, "Diane heads down to meet the next arrivals. On this day, nobody walked in alone."],
    ],
  },
  {
    n: "II", title: "The Gathering",
    intro: "Coats on, hands shaking, stories starting. The whole campus in one place.",
    photos: [
      [8, "The campus gathers under the chandeliers. Old friends, new faces, and everyone in between."],
      [9, "Rocking chairs and easy talk on the balcony. The slow, unhurried time a holiday is meant for."],
      [10, "Inside, every corner fills with conversation. Folk art on the walls, warmth in the room."],
      [11, "Tim Boatright, our Operations Manager (center), sharing the couch and a laugh. The people who run the work came to share the day."],
      [12, "Tim Downs, our Intern Coordinator (right), with friends on the porch. Bright shirts, brighter smiles."],
      [13, "Heather Alexander, PMC, with her husband. Leadership here means a seat at the same table."],
      [14, "A family affair: resident supporters who stand with our people long after the holiday ends."],
      [15, "Settled in on the leather couches. Neighbors becoming friends, one conversation at a time."],
    ],
  },
  {
    n: "III", title: "Faces of the Day",
    intro: "Every person here has a story. On Thanksgiving, each one had a place.",
    photos: [
      [16, "Childers (right) with the Men on a Mission. Brothers who keep showing up for one another."],
      [17, "Tina and Zach, side by side. Some of the best moments of the day were the quiet ones."],
      [18, "Kathy on the balcony, completely at ease. Peace looks good on people."],
      [19, "Claudia, smiling in the crisp autumn air. A long way from where the year began."],
      [20, "Q Burgess, relaxed and right at home. That is the whole point."],
      [21, "Partnership you can see: Men on a Mission, standing shoulder to shoulder."],
      [22, "Charisse, waiting on the feast and looking like she belongs here. Because she does."],
      [23, "Ashley, taking it all in before the dining room opens."],
    ],
  },
  {
    n: "IV", title: "The Feast",
    intro: "Full tables, full plates, and served with dignity. That is what a Good Samaritan does.",
    photos: [
      [24, "And then, the feast. A full dining room, tables loaded, nearly every seat taken."],
      [25, "Diane Smith serving pie. The woman who greeted everyone at the door made sure nobody left without dessert."],
      [26, "The volunteers behind the line. Serving spoons ready. This is what a Good Samaritan looks like."],
      [27, "The line moves and the plates fill. Turkey, all the sides, and seconds for anyone who asked."],
      [28, "Plate in hand and a smile to match. Being served with dignity changes how a meal tastes."],
      [29, "Shoulder to shoulder in line: staff, residents and guests, all waiting for the same good thing."],
      [30, "Generous helpings, given freely. No tickets, no questions. Just come and eat."],
      [31, "Andi Whittle at the table next to Tim, Resident Coordinator. Full plates, full hearts, and a long, easy afternoon."],
    ],
  },
  {
    n: "V", title: "Thankful",
    intro: "We came as a campus. We left as family.",
    photos: [
      [32, "The Men on a Mission after the meal. Grateful, full, and a little goofy, the way family photos always are."],
      [33, "One more, standing tall. This is what community looks like when it decides to show up. Thank you, House of Blues."],
    ],
  },
].map((c) => ({ ...c, photos: c.photos.map(([n, caption]) => ({ n, src: img(n), caption })) }));

export const FEAST_PHOTOS = FEAST_CHAPTERS.flatMap((c) => c.photos);
