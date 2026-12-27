// Shared between the public pair form and the authorized PIN dialog.
function pinPad(input, pad, count) {
  const update=()=>{count.textContent="已输入 "+input.value.length+" 位";};
  input.addEventListener("input",update);
  input.addEventListener("paste",e=>{
    const text=e.clipboardData?.getData("text");
    if(text && (!/^[0-9]+$/.test(text) ||
        input.value.length-input.selectionEnd+input.selectionStart+text.length>input.maxLength)){
      e.preventDefault();
      count.textContent="请粘贴不超过 "+input.maxLength+" 位的数字";
    }
  });
  for(const text of [..."123456789","清空","0","退格"]){
    const key=document.createElement("button");
    key.type="button";
    key.textContent=text;
    key.addEventListener("click",()=>{
      if(input.disabled)return;
      // Do not focus the input here. In-app browsers may suppress the OS keyboard.
      if(text==="清空")input.value="";
      else if(text==="退格")input.value=input.value.slice(0,-1);
      else if(input.value.length<input.maxLength)input.value+=text;
      input.dispatchEvent(new Event("input",{bubbles:true}));
    });
    pad.append(key);
  }
  return ()=>{input.value="";update();};
}
