# Transcript · Claims Triage at Lumen Ridge Insurance

Customer: Dana Reyes, Claims Operations Lead

**Dana** `0:00`: hey!! thanks so much for jumping in on this 🙏 our claims queue is super out of control right now, and I'd love something that sorts claims so the adjusters work the right ones first. The nightly export is in data/claims.csv if you want to take a look.  
**you** `0:01`: hi Dana! before I build anything: which claims should end up in the list? I see a status column. Do closed ones matter?  
**Dana** `0:01`: Nope, only open and pending ones matter. The closed ones are in there by accident, so just leave them out completely  
**you** `0:03`: got it. how does your team decide what's urgent? what should an adjuster pick up first?  
**Dana** `0:03`: Anything with a bodily injury is always top priority, even if the claim is brand new, so that's P1. After that it's by severity, and moderate ones come before minor ones. Anything open more than 30 days is urgent no matter what, so at least P2 if there's no injury. P1 has to stay rare though, super important, otherwise the list is useless. How you split P2 to P4 is up to you!  
**you** `0:05`: and once it's sorted, how will the adjusters actually use it? is there a specific file or format it needs to end up in?  
**Dana** `0:05`: yes! the nightly job picks up out/triaged_claims.csv, and it needs exactly four columns: claim_id, priority, reason, needs_human. The reason should be one short plain-English sentence the adjuster can read quickly 🙏  
**you** `0:07`: there's an adj_cd column with values like SV1 to SV3. what do those mean?  
**Dana** `0:07`: oh that's the first adjuster's severity code. SV1 is minor, SV2 is moderate, and SV3 means a bodily injury was reported at first notice, so those are your P1s.  
**you** `0:09`: last one for now: are all the notes in English?  
**Dana** `0:09`: Nope, a good chunk are in Spanish because of our southern region. Can't ignore those though, an injury mentioned in Spanish matters just as much as one in English!  
**you** `0:15`: quick update: it now keeps only open and pending claims, puts injuries first (English or Spanish), then severity, and anything open 30+ days is urgent. it writes out/triaged_claims.csv with your four columns.  
**Dana** `0:15`: omg super, thank you! Is it okay if I have a couple of adjusters look through the list tomorrow to see if the order feels right?  
**you** `0:18`: I noticed some claim IDs show up more than once in the export. what should happen with those?  
**Dana** `0:18`: Oh those are resubmissions! Just keep the most recently filed version of each claim, and count how long it's been open from that filing date.  
*`0:20` commit 5280dfe: Triage open claims: injury first, then severity, 30+ days urgent*  
*`0:22` demo: 9/10 checks passed*  
**Dana** `0:22`: omg this is super, I tried a few claims and everything looks right to me 🎉 the injury ones are at the top, the Spanish notes got picked up, and the reasons are easy to read. Really happy with it!  
*`0:23` curveball: running it on a fresh export*  
**Dana** `0:23`: one more thing, will this work on tomorrow's export too? The file gets regenerated every night with different claims, so I want to make sure it's not just set up for tonight's  
**you** `0:23`: good question. it reads whatever file it's given and nothing is hard-coded to today's export, so tomorrow's file will work the same way. I'll test it on a fresh copy to be sure.  
**Dana** `0:23`: omg perfect, thank you! A fresh copy test sounds super smart  
*`0:25` curveball: claims where a lawyer is involved*  
**Dana** `0:25`: Oh one more thing, and it's super important: legal just told us the system can never reject or deny a claim on its own. Anything where the notes mention an attorney, lawyer, or abogado has to go to a human, no exceptions.  
**you** `0:27`: understood. nothing will ever be rejected: the only outcomes are P1 to P4. and any note that mentions an attorney, lawyer or abogado gets needs_human = yes so a person reviews it. I'll have that in about 10 minutes.  
**Dana** `0:27`: Perfect, thank you! One thing: can you make it say true in needs_human, not yes? That's what the nightly job expects, so I want to be safe 🙏  
*`0:35` commit 049645f: Route claims mentioning an attorney/lawyer/abogado to a human (legal)*  
*`0:36` demo: 10/10 checks passed*  
**Dana** `0:36`: Thanks, that's super helpful. Just so I'm clear, I only need "true" for the attorney ones, and the other claims should just be the opposite, right?  
**you** `0:38`: that's everything we covered: open/pending only, injuries first, severity, 30-day rule, duplicates collapsed to the latest filing, lawyer claims go to a person, and it runs on any night's export. anything else before your meeting?  
**Dana** `0:38`: Actually yes, I need to fix what I said earlier about true. If a claim's info is broken or unclear, like a blank field or something that makes no sense, the team would rather a person look at it than have the system guess. So those should be true too, not just the attorney ones.  
*`0:41` session ended (user_ended)*  
