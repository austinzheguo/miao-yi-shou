// The lettering is laid out by its ink bounds, independent of installed fonts.
// All placements use 70 × 100 face coordinates. Preserve the TTF contours,
// including the fine strokes inside 萬, without artificial stroke expansion.
import {duobaota} from "./sumi_duobaota.mjs";

function glyph(ch,cx,cy,width,height) {
  const [left,bottom,right,top,d]=duobaota[ch];
  const sx=width/(right-left),sy=height/(top-bottom);
  const matrix=[sx,0,0,-sy,cx-(left+right)*sx/2,cy+(top+bottom)*sy/2];
  return `<path data-glyph="${ch}" transform="matrix(${matrix.join(" ")})" d="${d}"/>`;
}

const ranks=[
  ["一",35,31.5,44,10.6], ["二",35,31.5,46,23], ["三",35,31,47,29.5],
  ["四",35,31.3,48,27.5], ["伍",35,30.8,49,30], ["六",35,30.8,46,30],
  ["七",35,31,44,29.5], ["八",35,31,48,26], ["九",35,31,47,30]
].map(spec=>glyph(...spec));
export const wanGlyph=`<g id="wan">${glyph("萬",35,71.5,41,44)}</g>`;
export const rankArt=(j,ink,red)=>
  `<g fill="${ink}">${ranks[j]}</g><g fill="${red}"><use href="#wan"/></g>`;

const honors={
  E:glyph("東",35,54,51,60), S:glyph("南",35,54,46,57),
  W:glyph("西",35,54,46,46), N:glyph("北",35,54,50,45),
  P:"", F:glyph("發",35,54,52,51), C:glyph("中",35,54,42,61)
};
export const honorArt=(key,color)=>`<g fill="${color}">${honors[key]}</g>`;
