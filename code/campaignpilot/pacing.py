"""One sequential scheduler per model, shared by its text and image roles."""
import os
import time
from collections import deque


class Pause(RuntimeError):
    """Stop without marking unattempted cases failed."""


class Schedule:
    def __init__(self,role):
        def limit(unit):
            value=int(os.getenv("CP_"+role+"_"+unit,os.getenv("CP_GEMINI_"+unit,"0")))
            if value<0:
                raise Pause("Gemini pacing limits must be nonnegative")
            return value
        self.rpm,self.tpm=limit("RPM"),limit("TPM")
        self.rpd=limit("RPD")
        self.daily=deque()
        self.calls=deque()
        self.until=0

    def cooldown(self,delay):
        self.until=max(self.until,time.time()+delay)
        return self.until

    def reserve(self,tokens,notify):
        if self.tpm and tokens>self.tpm:
            raise Pause("Gemini single request exceeds configured TPM. Check the configured project budget.")
        now=time.time()
        while self.calls and self.calls[0][0]+60<=now:
            self.calls.popleft()
        at=max(now,self.until)
        if self.calls and self.rpm:
            at=max(at,self.calls[-1][0]+60/self.rpm)
            if len(self.calls)>=self.rpm:
                at=max(at,self.calls[-self.rpm][0]+60)
        if self.tpm:
            used=sum(t for _,t in self.calls)
            for stamp,t in self.calls:
                if used+tokens<=self.tpm:
                    break
                at=max(at,stamp+60)
                used-=t
        delay=at-now
        if delay>0:
            notify(delay)
            if delay>300:
                raise Pause(f"Gemini cooldown {delay:.1f}s. Resume after reset.")
            time.sleep(delay)
        stamp=max(time.time(),at)
        while self.daily and self.daily[0]+86400<=stamp:
            self.daily.popleft()
        if self.rpd and len(self.daily)>=self.rpd:
            raise Pause("Gemini configured rolling daily request cap reached. Resume after reset.")
        self.daily.append(stamp)
        self.calls.append((stamp,tokens))
        return delay

    def actual(self,tokens):
        if self.calls and type(tokens) is int and tokens>=0:
            self.calls[-1]=(self.calls[-1][0],tokens)
