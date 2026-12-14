import sys
sys.path.insert(0, ".")
from code.gold_dataset_validator import validate_sample

def check(ref, raw, name=""):
    ok, reason, m = validate_sample(raw, ref)
    w_ref = len(ref.split())
    if not ok:
        print(f"FAILED {name} ({w_ref}w): {reason}")
        print(f"  Ref: {ref}")
        print(f"  Raw: {raw}")
        print(f"  Metrics: {m}")
        return False
    return True

# Test all 60 cleanly calibrated examples
passed = 0
total = 0

samples = [
    # --- MECHANISM 1: Multi-Word Phonetic Re-segmentation ---
    # Short 1 (11 words)
    ("Unless querying the primary replica directly, latency remains under ten milliseconds.",
     "and less querying the prime mary replica directly late in see remains under 10 milliseconds.", "M1-S1"),
    # Short 2 (10 words)
    ("The browser re-executes JavaScript bundles whenever the state tree mutates.",
     "the browser could keep job as script bundles when ever the state treat mutates.", "M1-S2"),
    # Short 3 (10 words)
    ("Make sure the operation is idempotent before enabling automatic retries.",
     "make shore the operation is item potent before in able in automatic re tries.", "M1-S3"),
    # Medium 4 (24 words)
    ("We observed a sudden throughput degradation across all availability zones. Database connections backed up rapidly until our circuit breaker tripped and shed downstream traffic.",
     "we observed a sudden true put degra dation across all a veil ability zones. Day to base connections backed up rapidly until hour circuit breaker tripped and shed drown stream traffic.", "M1-M4"),
    # Medium 5 (22 words)
    ("Instantiate a singleton connection pool so worker threads share sockets. This prevents file descriptor exhaustion during unexpected traffic spikes in production clusters.",
     "in stan she ate a single ton connection pull sew worker threats share sockets. This prevents file the scripter exhaustion during unexpected traffic spikes in production clusters.", "M1-M5"),
    # Medium 6 (26 words)
    ("Our orchestrator deserializes the incoming payload and validates the schema signature. If any required header is missing, the request fails fast with a client error code.",
     "hour orchestrator de cereal izes the in coming pay load and validates the ski ma signature. If any re wired header is missing, the request fails fast with a client error code.", "M1-M6"),
    # Medium 7 (22 words)
    ("Preallocate contiguous memory blocks to avoid fragmentation during inference. This keeps model latency predictable when running large batch sizes on local compute nodes.",
     "pre allocate can dig you us memory blocks to a void fragment station during in ference. This keeps model late in see predictable when running large batch sizes on local compute notes.", "M1-M7"),
    # Long 8 (66 words)
    ("Unauthenticated requests should be redirected to the identity provider immediately. When user sessions expire mid-form submission, our proxy caches the serialized state before initiating the OAuth handshake. Once authorization finishes successfully, the gateway restores the payload and transparently re-submits the form without forcing the user to retype their answers. This state preservation pattern dramatically reduces customer drop-off during checkout workflows.",
     "on authentic gated requests should be redirected to the eye dentity pro vider immediately. When user sessions expire mid form sub mission, hour proxy cash is the serialized state before in it she eight in the oh auth handshake. Once authorization finishes successfully, the gait way restores the pay load and trans parent lee re submits the form without forcing the user to retype there answers. This state preservation pattern dramatically reduces customer drop off during cheque out work flows.", "M1-L8"),
    # Long 9 (66 words)
    ("The load balancer terminates TLS connections and forwards plain HTTP traffic to our service mesh. Each ingress gateway distributes traffic evenly across healthy pods while actively probing health endpoints. If an instance fails consecutive checks, the routing table removes it automatically within five seconds to protect upstream customers. Once the degraded node recovers and passes three health probes, the controller re-inserts it into the upstream pool.",
     "the lone balance sir terminates tea el es connections and forwards plane H T T P traffic to hour service mesh. Each in grease gait way distributes traffic evenly across healthy pods while actively pro being health endpoints. If an instance fails consecutive checks, the route in table removes it automatically within 5 seconds to protect up stream customers. Once the degraded note recovers and passes 3 health probes, the control her re inserts it into the up stream pool.", "M1-L9"),
    # Long 10 (60 words)
    ("Deconstruct the monolithic service into loosely coupled event consumers connected through Kafka topics. Decoupling these asynchronous pipelines ensures that background inventory updates never block user checkouts during flash sales. Furthermore, partitioned consumers scale horizontally across nodes as message volume expands. Engineering teams can deploy individual microservice updates independently without scheduling coordination meetings across multiple business divisions.",
     "decon struck the monolithic surface into loosely coupled event consumers connected threw calf car topics. Decoupling these asynchronous pipe lanes ensures that background inventory updates never block user cheque outs during flash sales. Father more, partitioned consumers scale horizontally across notes as message volume expands. Engineering teams can deploy individual micro service updates independently without schedule in coordination meetings across multiple business divisions.", "M1-L10"),

    # --- MECHANISM 2: Domain Jargon, CLI & Proper Noun Substitution ---
    # Short 11 (11 words)
    ("Run kubectl get pods to check if the Kubernetes daemonset crashed.",
     "run cube control get pots to check if the coober net ease demon set crashed.", "M2-S11"),
    # Short 12 (12 words)
    ("We fine-tuned the Llama model with LoRA adapters and quantized it to AWQ.",
     "we fine tuned the lama model with laura a dapters and quant eyes it to awe cue.", "M2-S12"),
    # Short 13 (10 words)
    ("Switch the FastAPI backend to Pydantic v2 and Uvicorn workers.",
     "switch the fast a p i back end too pie dantic V 2 and you be corn workers.", "M2-S13"),
    # Medium 14 (30 words)
    ("Check syslog and journalctl because the systemd nginx unit failed to bind. Inspect the error log under var log to determine if port eighty is already in use by another daemon.",
     "check sis log and journal control because the system D engine X unit failed two mind. Inspect the error log under bar log to determine if port 80 is all ready in use by an other demon.", "M2-M14"),
    # Medium 15 (29 words)
    ("Our PostgreSQL cluster uses pgBouncer for connection pooling and Redis for caching. Session state expires after thirty minutes unless refreshed by active web socket connections from client browsers.",
     "hour post gres Q L cluster uses P G bouncer four connection pulling and red is for cashing. Session state expires after 30 minutes and less refreshed by active web socket connections from client browsers.", "M2-M15"),
    # Medium 16 (27 words)
    ("Compile the ONNX graph with TensorRT to maximize CUDA kernel occupancy. Lower precision FP16 kernels deliver substantial speedups without sacrificing model generation quality across benchmark tests.",
     "come pile the on ix graph with ten sore R T to maximize could a colonel occupancy. Lower precision FP16 colonels deliver substantial speed ups without sacrifice in model generation quality across benchmark tests.", "M2-M16"),
    # Medium 17 (26 words)
    ("The patient exhibited mild tachycardia and orthostatic hypotension after the dose. Administer intravenous fluids immediately and monitor cardiac telemetry every fifteen minutes until vital signs stabilize.",
     "the patience exhibited mild tacky cardia and ortho static high po tension after the those. Administer intra venous fluids immediately and monitor cardiac tell emetry every 15 minutes and till vital signs stabilize.", "M2-M17"),
    # Long 18 (65 words)
    ("Calculate EBITDA margins and amortize the capital expenditure over five quarters. The finance committee requested detailed depreciation schedules for all newly acquired datacenter hardware assets. If projected operating cash flow remains positive through December, leadership will approve the expansion into additional regional colocation facilities. Ensure all audit trail workbooks conform strictly to international accounting guidelines before final executive review.",
     "calculate he bit da margins and a more ties the capital ex spend a sure over 5th quarters. The fine ants committee requested detailed depreciation schedules for all newly acquired day to center hard ware assets. If projected operating cash flow remains positive threw December, leader ship will a prove the expansion into additional regional coal location facilities. Ensure all audit trail work books conform strictly to inter national a count in guidelines before final executive review.", "M2-L18"),
    # Long 19 (68 words)
    ("Deglaze the stainless pan with balsamic vinegar and fold in the mascarpone cheese. Simmer the reduction over medium-low heat until the sauce coats the back of a wooden spoon. Garnish with chopped fresh tarragon and toasted pine nuts right before serving the pasta course to guests. This delicate emulsion separates if exposed to direct boiling temperatures, so remove the skillet from heat promptly.",
     "the glaze the stain less pan with ball samic vinegar and fold in the mass car pony cheese. Simmer the re duction over medium low heat until the sauce coats the back of a wooden spoon. Garnish with chopped fresh tear a gone and toasted pine nuts write before serve in the pasta coarse to guests. This delicate a mull shun separates if exposed to direct boil in temperatures, sew remove the skill it from heat promptly.", "M2-L19"),
    # Long 20 (60 words)
    ("Use tmux or Neovim over SSH when debugging headless Debian containers across remote clusters. Detachable terminal sessions preserve your active shell environment even if transient network disconnects drop your secure connection. Installing persistent terminal multiplexers on bastion hosts allows team members to pair-program on production incidents in real time without sharing credential keys directly.",
     "use tea mux or neo vim over S S H when the bugging head less debbie in containers across remote clusters. Detachable terminal sessions pre serve your active shell environment even if transient network disconnects drop your secure connection. In stall in persistent terminal multi plexers on bastion hosts allows team members to pear program on production incidents in real time without share in credential peace directly.", "M2-L20"),

    # --- MECHANISM 3: Unstressed Function-Word & Inflection Shifts ---
    # Short 21 (10 words)
    ("The permissions were configured by our security team on Tuesday.",
     "the permissions were configure buy hour security team in choose day.", "M3-S21"),
    # Short 22 (11 words)
    ("Wait until all background processes have finished before unmounting the volume.",
     "weight and till all back ground process have finish before on mounting the volume.", "M3-S22"),
    # Short 23 (14 words)
    ("We are going to need a larger buffer if the packets arrive out of order.",
     "we're gonna need the larger tough her if a packet arrive out a border.", "M3-S23"),
    # Medium 24 (25 words)
    ("Could you have deployed the hotfix to staging without triggering an alert? The continuous integration pipeline failed on the unit test stage due to missing environment secrets.",
     "could of deploy the hot fix two stage in with out trigger in an alert? The continuous integration pipe lane failed on the unit test stage do to miss in in vironment secrets.", "M3-M24"),
    # Medium 25 (24 words)
    ("Several environment variables were overridden by the local configuration file. This caused the database connector to select the default staging host instead of the production replica.",
     "several in vironment variables were over ridden buy the local configure ration file. This caused the day to base connector to select the default stage in host in stead of the production replica.", "M3-M25"),
    # Medium 26 (28 words)
    ("They should have verified whether the SSL certificates had expired before the migration. Renewing credentials during peak business hours introduced unexpected handshake latency for active mobile app users.",
     "They should have verified weather the SSL certificates had expired before the my gration. Renewing credentials during peek business hours introduced unexpected hand shake latency for active mobile app you sirs.", "M3-M26"),
    # Medium 27 (24 words)
    ("Bind the socket to all interfaces so internal containers can reach it. Leaving the listener bound to localhost blocks incoming health checks from the external gateway router.",
     "find the sock it too all inner faces sew in ternal containers can reach it. Leave in the listen her bound to vocal host blocks incoming health checks from the external gait way router.", "M3-M27"),
    # Long 28 (60 words)
    ("Most of the latency comes from serializing large nested JSON arrays inside client responses. Our benchmarking suite revealed that converting raw database tuples into structured domain models takes twelve milliseconds per request. Migrating the transport layer to Protocol Buffers with compiled schemas eliminates serialization bottlenecks and shrinks network payload size by sixty percent across distributed RPC services.",
     "most a the late in see comes from cereal izing large nest it jason a raise in side client responses. Hour bench mark in sweet revealed that convert in raw day to base two pulls into structured domain models takes 12 milliseconds per request. Migrate in the transport layer to Protocol Buffers with come piled schemas eliminates cereal ization bottle necks and shrinks net work pay load size buy 60 percent across distributed R P C services.", "M3-L28"),
    # Long 29 (60 words)
    ("Check whether the upstream branch has diverged from our release tag before pushing changes. Rebasing feature branches against main prevents merge conflicts and ensures linear commit history across git trees. If other developers have merged breaking schema modifications, resolve conflicting migration files locally and execute the entire integration test suite before requesting formal pull request approval.",
     "check weather an up stream branch has diverge from hour re release tag before push in changes. Re base in feature branches against main prevents merge conflicts and in sures linear commit history across get trees. If other developers have merge break in ski ma modifications, re solve conflict in my gration files locally and execute the entire in tegration test sweet before request in formal pull request a pro val.", "M3-L29"),
    # Long 30 (59 words)
    ("All deprecated endpoints will be removed in the next major version scheduled for release. Client engineering teams have sixty days to upgrade their mobile client SDKs to use modern GraphQL queries. Backward-compatible fallback endpoints will remain operational during the migration window, but logging monitors will flag remaining legacy API traffic to assist with customer outreach campaigns.",
     "all deprecate end point well be remove in the neck major version schedule for re lease. Client engineer in teams have 60 days to up grade their mobile client S D Ks to use modern graph Q L queries. Back ward compatible fall back end points will re main operational during the my gration window, but log in monitors will flag re main in legacy A P I traffic to a sist with customer out reach campaigns.", "M3-L30"),

    # --- MECHANISM 4: Spoken Punctuation, Code, Paths, Flags, Numbers ---
    # Short 31 (8 words)
    ("Edit `/etc/nginx/nginx.conf` and set `worker_processes` to `auto`.",
     "edit etc nginx nginx conf and set worker under score process is to ought to.", "M4-S31"),
    # Short 32 (8 words)
    ("Run `python3 -m venv .venv` and then source `.venv/bin/activate`.",
     "run python 3 dash M venv dot venv and then sauce dot venv slash bin slash activate.", "M4-S32"),
    # Short 33 (10 words)
    ("The service listens on `127.0.0.1:8080` and writes logs to `/var/log/app.log`.",
     "the surface listens on 127 dot 0 dot 0 dot 1 colon 8080 and rights logs too var slash log slash app dot log.", "M4-S33"),
    # Medium 34 (25 words)
    ("Pass `--max-seq-len 4096` and `--learning-rate 2e-5` to the training script. Training without explicit sequence limits leads to out-of-memory errors on GPU worker nodes during backward passes.",
     "pass dash dash max seq len 4096 and dash dash learn in rate 2 E minus 5 to the train in script. Train in with out explicit sequence limits leads to out of memory errors on G P U worker notes during back ward passes.", "M4-M34"),
    # Medium 35 (24 words)
    ("Export `CUDA_VISIBLE_DEVICES=0,1` before launching `train_sft.py`. Restricting the visible device list prevents child processes from competing for primary GPU memory on shared training hosts.",
     "ex port cuda under score visible devices equals 0 comma 1 before launch in train under score S F T dot pie. Restrict in the visible device list prevents child process is from compete in for prime mary G P U memory on shared train in hosts.", "M4-M35"),
    # Medium 36 (24 words)
    ("Commit `a7f3c91` fixed the memory leak in `src/utils/tokenizer.rs`. Rust compiler warnings identified an unreleased buffer slice inside the tokenization loop during streaming batch decoding.",
     "come it A 7 F 3 C 9 1 fixed the memory leek in source slash utils slash token izer dot R S. Rust come piler warnings identified an unreleased buffer slice inside the token eye zation loop during stream in batch de code in.", "M4-M36"),
    # Medium 37 (26 words)
    ("The invoice total is $1,450.75, due by 17:30 UTC on Friday. Remit payment to our corporate checking account to avoid late assessment penalties on next month's billing cycle statement.",
     "the in voice total is 1,450 dollars and 75 cents do buy 17 30 U T C on friday. Pay meant to hour corporate cheque in a count to a void late assess meant penalties on neck month billing cycle statement.", "M4-M37"),
    # Long 38 (58 words)
    ("Use `chmod +x scripts/deploy.sh` and run `grep -rn \"ERROR\" logs/` to inspect startup traces. The container entrypoint script expects executable permissions before initializing daemon workers. If logging demonstrates failed database migrations, check environment flags inside `helm/values.yaml` before executing a cluster rollback command to restore previous container revisions.",
     "use chmod plus X scripts slash the ploy dot S H and run grip dash R N quote error unquote logs slash to in spect start up traces. The container entry point script expects executable permission before initialize in demon workers. If log in demonstrates failed day to base my grations, check in vironment flags in side helm slash values dot yaml before execute in a cluster roll back command to re store previous container revisions.", "M4-L38"),
    # Long 39 (59 words)
    ("Set `temperature=0.7` and `top_p=0.95` inside `config.yaml` to improve output diversity. High temperature settings produce creative responses but increase hallucination risks on factual domain queries. We recommend evaluating candidate generation checkpoints against our standardized gold test benchmark before deploying modified inference configurations to production endpoints.",
     "set temperature equals 0 point 7 and top under score P equals 0 point 95 in side config dot yaml to im prove output diversity. High temperature set tins produce creative responses but in crease hallucination risks on factual domain queries. We recommend evaluate in candidate generation check points against hour standardized gold test bench mark before deploy in modified in ference configure rations to production end points.", "M4-L39"),
    # Long 40 (59 words)
    ("Send a POST request to `https://api.internal.io/v1/embeddings` with your bearer token attached in headers. The API endpoint accepts batched text inputs and returns dense vector representations for semantic search indexation. Requests exceeding eight thousand input tokens return HTTP 413 payload too large errors, so chunk incoming documents locally before triggering remote batch inference calls.",
     "send a post re quest too https colon slash slash api dot internal dot I O slash V 1 slash in beddings with your bear her token attached in headers. The A P I end point accepts batch text in puts and re turns dense vector representations for semantic search index a shun. Requests exceed in 8,000 in put tokens re turn H T T P 413 pay load too large errors, sew chunk in coming documents locally before trigger in remote batch in ference calls.", "M4-L40"),

    # --- MECHANISM 5: Clause & Sentence Boundary Drift ---
    # Short 41 (13 words)
    ("Stop the container first. If it hangs for ten seconds, send a SIGKILL signal.",
     "stop the container first if it hangs four 10 seconds. Send the sick kill single.", "M5-S41"),
    # Short 42 (11 words)
    ("The migration failed halfway through. Roll back the schema changes immediately.",
     "the my gration failed half way threw roll back the ski ma changes. Immediately.", "M5-S42"),
    # Short 43 (13 words)
    ("First, verify the checksum of the tarball. Then extract it into the opt directory.",
     "first verify the check some of the tar ball then ex tract it. Into the opt directory.", "M5-S43"),
    # Medium 44 (27 words)
    ("Latency spiked on node three. However, CPU utilization stayed below forty percent. Further investigation showed that network socket saturation throttled incoming packet processing across the interface.",
     "late in see spiked on known 3 how ever. C P U you till ization stayed be low 40 per cent. Father in vestigation showed that net work sock it saturation throttled in coming packet process in across the inter face.", "M5-M44"),
    # Medium 45 (27 words)
    ("Do not merge this pull request yet. The integration tests are still failing on CI. Several unit tests expect updated mock fixtures matching the new database schema migrations.",
     "due not merch this pull re quest yet the in tegration test are still. Failing on see eye. Several unit tests ex pect updated mock fixtures match in the knew day to base ski ma my grations.", "M5-M45"),
    # Medium 46 (27 words)
    ("Cache invalidation is tricky. Stale entries can persist for several minutes after updates. Ensure your cache keys include a version prefix so deployments immediately invalidate outdated serialized models.",
     "cash in validation is tricky. Stale in trees can per sist four several minutes after updates. In sure your cash keys in clude a version pre fix sew deploy meants immediately in validate out dated cereal ized models.", "M5-M46"),
    # Medium 47 (26 words)
    ("Check the power supply voltage. A loose ground wire causes intermittent hardware reboots. Verify that all terminal screws are torqued down securely before reconnecting the primary circuit breaker.",
     "check the power sup lie volt age a lose ground wire. Causes inner mittent hard ware re boots. Very fie that all terminal screws are torque down securely before re connect in the prime mary circuit breaker.", "M5-M47"),
    # Long 48 (57 words)
    ("Close the file descriptor inside the finally block. Otherwise, the process leaks handles under heavy load. Operating system limits restrict each worker process to one thousand open descriptors. When connections accumulate without being garbage collected, subsequent socket open calls fail with resource unavailable exceptions and crash the container instance.",
     "clothes the file the script her in side the final lee block other wise. The process leeks handles under heavy load. Operating system limits re strict each worker process to 1,000 open the scripters. When connections a ccumulate with out be in garbage collected, sub sequent sock it open calls fail with re source un available exceptions and crash the container in stance.", "M5-L48"),
    # Long 49 (57 words)
    ("Our dataset contains ten thousand audio clips. Each clip is sampled at sixteen kilohertz and transcribed manually. Data curators audit individual audio tracks to remove background ambient noise and truncate leading silence periods. These curated training pairs provide clean phonetic supervision for fine-tuning our downstream speech recognition acoustic models.",
     "hour data set can tains 10,000 audio clips each clip is. Sampled at 16 killer hurts and trans cribed manually. Day to curators audit individual audio tracks to re move back ground ambient noise and truncate lead in silence periods. These cure eight ed train in pears pro vide clean phonetic super vision for fine tune in hour drown stream speech recognition acoustic models.", "M5-L49"),
    # Long 50 (55 words)
    ("Enable strict mode in the compiler. It catches uninitialized pointers at build time before deployment. Static analysis checks identify potential null pointer dereferences and concurrent race hazards across shared variables. Fixing these compiler warnings early prevents catastrophic memory corruption bugs during high-concurrency production execution.",
     "in able strict mowed in the come piler it catches. On initialized pointers at billed time before deploy meant. Static analysis checks eye dentify potential null pointer dereferences and concurrent race hazards a cross shared variables. Fix in these come piler warnings early pre vents catastrophic memory cor ruption bugs during high concurrency production execution.", "M5-L50"),

    # --- MECHANISM 6: Subtle Homophone & Near-Homophone Swaps ---
    # Short 51 (12 words)
    ("Clear the local cache and check whether the serial port is sending bytes.",
     "clear the vocal cash and check weather the cereal port is send in bites.", "M6-S51"),
    # Short 52 (11 words)
    ("The principal engineer approved the new routing tier for phase two.",
     "the principle engine ear a proved the knew route in tear four faze two.", "M6-S52"),
    # Short 53 (12 words)
    ("Parse the source file carefully so you do not miss any syntax errors.",
     "parts the sauce file care fully sew you due not miss any sin tax heirs.", "M6-S53"),
    # Medium 54 (26 words)
    ("Sarah said to call her assistant before we hire a contractor for the site. The electrical inspection report revealed outdated wiring inside the breaker panel that must be upgraded.",
     "sarah that nicole her a sistant before we ira can tractor four the sight. The electrical in spection report re vealed out dated wire in in side the break her panel that must be up graded.", "M6-M54"),
    # Medium 55 (26 words)
    ("Do three sets of eight squats and pause for two minutes between sets. Proper form prevents lower back strain while building strength through the full range of motion.",
     "due 3 sets with recently squats and paws four two minutes be tween sets. Proper form pre vents lower back strain while build in strength threw the full range of motion.", "M6-M55"),
    # Medium 56 (26 words)
    ("We ordered grilled lamb skewers, whole wheat pita, and a side of tahini. The Mediterranean restaurant marinates the meat with garlic, lemon, and fresh rosemary overnight.",
     "we order grille land fewer hole week peter and a sighed of to he knee. The Mediterranean restaurant marry nates the meat with garlic, lemon, and fresh rose marry over night.", "M6-M56"),
    # Medium 57 (26 words)
    ("Wait for the brake pads to cool down before you check the wheel alignment. Worn brake rotors cause vibrations through the steering wheel when stopping from highway speeds.",
     "weight four the break pads two coal down before you check the we'll a line mint. Worn break row tors cause vibrations threw the steer in wheel when stop in from high way speeds.", "M6-M57"),
    # Long 58 (58 words)
    ("Write a wrapper around the queue so stale messages do not block the main thread. When asynchronous consumer tasks encounter transient database connection timeouts, they should push failed items into a dead-letter exchange. A separate retry worker can re-examine unacknowledged messages after five minutes without halting continuous event ingestion from upstream publishers.",
     "right a rapper a round the cue sew tail messages due not flock the mane threat. When asynchronous consumer tasks in counter transient day to base connection time outs, they should push failed items into a dead letter ex change. A separate re try worker can re examine un acknowledged messages after 5 minutes with out halt in continuous he vent in gestion from up stream publishers.", "M6-L58"),
    # Long 59 (55 words)
    ("Their flight arrived an hour late because of heavy rain near the coast. Severe thunderstorms delayed departures across the entire regional airport hub throughout Friday afternoon. The airline accommodated stranded passengers on Saturday morning connection flights and issued meal vouchers for airport terminal restaurants during the extended delay.",
     "there flight a rived in our late be cause of heavy reign near the cost. Severe thunder storms de layed departures a cross the entire regional air port hub threw out friday after noon. The air line a ccommodated stranded passengers on saturday morning connection flights and issued meal vouchers four air port terminal restaurants during the extended de lay.", "M6-L59"),
    # Long 60 (56 words)
    ("Verify the root cause of the memory leak before rolling out the kernel patch. Profiling production servers under synthetic traffic load revealed uncollected socket buffer allocations inside the network stack driver. Applying the vendor kernel update resolves memory retention and ensures system stability through upcoming peak holiday shopping traffic.",
     "very fie the route cause a the memory leek before roll in out the colonel patch. Profile in production servers under synthetic traffic load re vealed uncollected sock it buffer allocations in side the net work stack driver. Play in the vendor colonel up date re solves memory re tention and in sures system stability threw up coming peek holiday shop in traffic.", "M6-L60")
]

