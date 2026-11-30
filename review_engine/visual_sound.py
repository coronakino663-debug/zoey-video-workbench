"""Clearly-labelled local audition sounds; exact bound user assets always take precedence."""
import wave
import numpy as np

def synthesize(kind,path):
    rate=48000;t=np.arange(round(rate*.65))/rate;rng=np.random.default_rng(23)
    if kind=='pling':
        sig=(np.sin(2*np.pi*1568*t)+.35*np.sin(2*np.pi*3136*t))*np.exp(-t*9)*.20
    elif kind=='correct':
        sig=np.sin(2*np.pi*np.where(t<.11,880,1320)*t)*np.exp(-t*7)*.20
    elif kind=='error':
        hz=np.where(t<.15,220,164.81);sig=(np.sin(2*np.pi*hz*t)+.28*np.sin(2*np.pi*hz*3*t))*np.exp(-t*8)*.17
    elif kind=='flash':
        sig=(np.sin(2*np.pi*(1700*t+2400*t*t))*.12+rng.normal(0,.035,len(t)))*np.exp(-t*9)
    elif kind=='whoosh':
        noise=rng.normal(0,1,len(t));smooth=np.convolve(noise,np.ones(13)/13,mode='same')
        sig=smooth*np.exp(-((t-.14)/.08)**2)*.40
    else:raise ValueError('未知合成试听音')
    sig*=np.minimum(1,t/.008)
    with wave.open(str(path),'wb') as f:
        f.setparams((1,2,rate,0,'NONE','not compressed'));f.writeframes((sig.clip(-1,1)*32767).astype('<i2').tobytes())
