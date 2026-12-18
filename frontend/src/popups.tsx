import { createContext, useCallback, useContext, useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { X } from 'lucide-react'
import { t } from './language'

export function ScreenPopover({children,className='',matchAnchor=true,onDismiss}:{
  children:ReactNode;className?:string;matchAnchor?:boolean;onDismiss?:()=>void
}) {
  const popup=useRef<HTMLDivElement>(null)
  const dismiss=useRef(onDismiss)
  dismiss.current=onDismiss
  useLayoutEffect(()=>{
    const element=popup.current!
    const anchor=element.parentElement!
    element.showPopover()
    const margin=8, gap=4
    function position() {
      const viewport=window.visualViewport
      const left=viewport?.offsetLeft??0, top=viewport?.offsetTop??0
      const right=left+(viewport?.width??document.documentElement.clientWidth)
      const bottom=top+(viewport?.height??document.documentElement.clientHeight)
      const rect=anchor.getBoundingClientRect()
      const availableWidth=Math.max(0,right-left-2*margin)
      const heightLimit=(bottom-top)*.5
      element.style.maxWidth=availableWidth+'px'
      element.style.minWidth=matchAnchor?'0':Math.min(160,availableWidth)+'px'
      element.style.width=matchAnchor?Math.min(rect.width,availableWidth)+'px':'max-content'
      const width=element.getBoundingClientRect().width
      const below=Math.max(0,bottom-rect.bottom-gap-margin)
      const above=Math.max(0,rect.top-top-gap-margin)
      const preferredHeight=Math.min(element.scrollHeight,heightLimit)
      const opensAbove=below<preferredHeight&&above>below
      const available=opensAbove?above:below
      element.style.maxHeight=Math.min(available,heightLimit)+'px'
      element.style.left=Math.max(left+margin,Math.min(matchAnchor?rect.left:rect.right-width,right-margin-width))+'px'
      const height=element.getBoundingClientRect().height
      const intendedTop=opensAbove?rect.top-gap-height:rect.bottom+gap
      element.style.top=Math.max(top+margin,Math.min(intendedTop,bottom-margin-height))+'px'
      element.style.visibility=rect.bottom>top&&rect.top<bottom&&rect.right>left&&rect.left<right?'visible':'hidden'
    }
    position()
    const observer=new ResizeObserver(position)
    observer.observe(anchor)
    observer.observe(element)
    function outside(event:PointerEvent) {
      if(!anchor.contains(event.target as Node))dismiss.current?.()
    }
    function escape(event:KeyboardEvent) {
      if(event.key==='Escape'&&dismiss.current){event.preventDefault();dismiss.current()}
    }
    window.addEventListener('resize',position)
    window.addEventListener('scroll',position,true)
    window.visualViewport?.addEventListener('resize',position)
    window.visualViewport?.addEventListener('scroll',position)
    document.addEventListener('pointerdown',outside)
    document.addEventListener('keydown',escape)
    return ()=>{
      observer.disconnect()
      window.removeEventListener('resize',position)
      window.removeEventListener('scroll',position,true)
      window.visualViewport?.removeEventListener('resize',position)
      window.visualViewport?.removeEventListener('scroll',position)
      document.removeEventListener('pointerdown',outside)
      document.removeEventListener('keydown',escape)
      element.hidePopover()
    }
  },[matchAnchor])
  return <div ref={popup} popover="manual" className={'screen-popover '+className}>{children}</div>
}

export function ModalDialog({title,children,footer,onClose,className=''}:{
  title:string;children:ReactNode;footer:ReactNode;onClose:()=>void;className?:string
}) {
  const dialog=useRef<HTMLDialogElement>(null)
  const id=useId()
  useLayoutEffect(()=>{
    const element=dialog.current!
    const viewport=window.visualViewport
    function fit() {
      const width=viewport?.width??document.documentElement.clientWidth
      const height=viewport?.height??document.documentElement.clientHeight
      element.style.maxWidth=Math.max(0,width-24)+'px'
      element.style.maxHeight=Math.max(0,height-24)+'px'
      element.classList.toggle('compact-dialog',height<280)
      element.style.left=((viewport?.offsetLeft??0)+width/2)+'px'
      element.style.top=((viewport?.offsetTop??0)+height/2)+'px'
    }
    fit()
    element.showModal()
    window.addEventListener('resize',fit)
    viewport?.addEventListener('resize',fit)
    viewport?.addEventListener('scroll',fit)
    return ()=>{
      window.removeEventListener('resize',fit)
      viewport?.removeEventListener('resize',fit)
      viewport?.removeEventListener('scroll',fit)
      element.close()
    }
  },[])
  return <dialog ref={dialog} className={'value-dialog '+className} aria-labelledby={id}
    onCancel={event=>{event.preventDefault();onClose()}}>
    <header className="dialog-heading"><h2 id={id}>{t(title)}</h2><button type="button" className="icon-button" aria-label={t('Close dialog')} onClick={onClose}><X size={20}/></button></header>
    <div className="dialog-content">{children}</div>
    <footer className="dialog-footer actions">{footer}</footer>
  </dialog>
}

type Confirmation = {message:string;resolve:(confirmed:boolean)=>void}
const ConfirmationContext=createContext<(message:string)=>Promise<boolean>>(async()=>false)

export function ConfirmationProvider({children}:{children:ReactNode}) {
  const [request,setRequest]=useState<Confirmation|null>(null)
  const pending=useRef<Confirmation|null>(null)
  const confirm=useCallback((message:string)=>new Promise<boolean>(resolve=>{
    if(pending.current){resolve(false);return}
    const next={message,resolve}
    pending.current=next
    setRequest(next)
  }),[])
  function finish(confirmed:boolean) {
    const current=pending.current
    pending.current=null
    setRequest(null)
    current?.resolve(confirmed)
  }
  useEffect(()=>()=>pending.current?.resolve(false),[])
  return <ConfirmationContext.Provider value={confirm}>
    {children}
    {request&&<ModalDialog title="Confirm" className="confirmation-dialog" onClose={()=>finish(false)} footer={<>
      <button type="button" className="button secondary" autoFocus onClick={()=>finish(false)}>{t('Cancel')}</button>
      <button type="button" className="button" onClick={()=>finish(true)}>{t('Confirm')}</button>
    </>}><p>{request.message}</p></ModalDialog>}
  </ConfirmationContext.Provider>
}

export const useConfirm=()=>useContext(ConfirmationContext)
