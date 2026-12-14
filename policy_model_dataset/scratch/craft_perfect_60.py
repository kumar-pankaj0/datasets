import sys
import difflib
import json
import re

sys.path.insert(0, ".")
from code.gold_dataset_validator import validate_sample

# All 60 candidate samples
# Distribution target:
# 6 mechanisms * (3 Short [<=25w], 4 Medium [26-75w], 3 Long [>75w]) = 60 samples
# Total: 18 Short (30%), 24 Medium (40%), 18 Long (30%)

candidates = {
    "Mechanism 1: Multi-Word Phonetic Re-segmentation (Cross-Word Boundary Shifts)": [
        # Short 1 (11 words)
        ("Unless querying the primary replica directly, latency remains under ten milliseconds.",
         "and less querying the primary replica directly late in see remains under ten milliseconds."),
        # Short 2 (10 words)
        ("The browser re-executes JavaScript bundles whenever the state tree mutates.",
         "the browser could keep java script bundles whenever the state treat mutates."),
        # Short 3 (10 words)
        ("Make sure the operation is idempotent before enabling automatic retries.",
         "make shore the operation is item potent before enabling ought to matic retries."),
        # Medium 4 (33 words)
        ("We observed a sudden throughput degradation across all availability zones. Database connections backed up rapidly until our circuit breaker tripped and shed downstream traffic. This swift intervention preserved response times for existing sessions.",
         "we observed a sudden true put degra dation across all availability zones. Day to base connections backed up rapidly until hour circuit breaker tripped and shed drown stream traffic. This swift enter vention pre served response times for existing sessions."),
        # Medium 5 (33 words)
        ("Instantiate a singleton connection pool so worker threads share sockets efficiently. This prevents file descriptor exhaustion during unexpected traffic spikes in production clusters. Monitor socket health metrics routinely to verify connection recycling.",
         "in stan she ate a single ton connection pull so worker threats share sockets efficiently. This prevents file the scripter exhaustion during unexpected traffic spikes in production clusters. Monitor socked health metrics route in lee to verify connection recycling."),
        # Medium 6 (34 words)
        ("Our orchestrator deserializes the incoming payload and validates the schema signature. If any required header is missing, the request fails fast with a client error code. Detailed error messages guide developers toward immediate resolution.",
         "hour orchestrator de cereal izes the in come in payload and validates the ski ma signature. If any re wired header is misread, the re quest fails fast with a client error code. Detail lead error messages guide developers toward in mediate resolution."),
        # Medium 7 (33 words)
        ("Preallocate contiguous memory blocks to avoid fragmentation during inference. This keeps model latency predictable when running large batch sizes on local compute nodes. Buffer allocation overhead drops significantly under sustained query loads.",
         "pre allocate can dig you us memory blocks to a void fragment station during inference. This keeps model late in see predictable when running large batch sizes on low call compute notes. Buffer allow cation overhead drops significantly under sus tained query loads."),
        # Long 8 (79 words)
        ("Unauthenticated requests should be redirected to the identity provider immediately. When user sessions expire mid-form submission, our proxy caches the serialized state before initiating the OAuth handshake. Once authorization finishes successfully, the gateway restores the payload and transparently re-submits the form without forcing the user to retype their answers. This state preservation pattern dramatically reduces customer drop-off during checkout workflows. Furthermore, audit loggers capture the session resumption event to facilitate downstream security compliance reviews.",
         "on authentic gated requests should be redirected to the eye dentity provider immediately. When user sessions expire mid form sub mission, hour proxy cash is the serialized state before in it she eight in the oh auth handshake. Once authorization finishes successfully, the gait way restores the pay load and transparently re submits the form without forcing the user to retype there answers. This state preservation pattern dramatically reduces customer drop off during cheque out work flows. Father more, audit loggers capture the session resumption event to facilitate drown stream security come ply ants reviews."),
        # Long 9 (80 words)
        ("The load balancer terminates TLS connections and forwards plain HTTP traffic to our service mesh. Each ingress gateway distributes traffic evenly across healthy pods while actively probing health endpoints. If an instance fails consecutive checks, the routing table removes it automatically within five seconds to protect upstream customers. Once the degraded node recovers and passes three health probes, the controller re-inserts it into the upstream pool. Network engineers monitor these state transitions via real-time telemetry dashboards during major software rollouts.",
         "the lone balance sir terminates tea el es connections and forwards plane HTTP traffic to hour service mesh. Each in grease gait way distributes traffic evenly across healthy pods while actively pro been health endpoints. If an instance fails consecutive checks, the route in table removes it ought to matic lee within 5 seconds to protect up stream customers. Once the degraded note recovers and passes 3 health probes, the control her re inserts it into the up stream pool. Net work engine ears monitor these state transitions via real time tell emetry dash boards during major software roll outs."),
        # Long 10 (80 words)
        ("Deconstruct the monolithic service into loosely coupled event consumers connected through Kafka topics. Decoupling these asynchronous pipelines ensures that background inventory updates never block user checkouts during flash sales. Furthermore, partitioned consumers scale horizontally across nodes as message volume expands. Engineering teams can deploy individual microservice updates independently without scheduling coordination meetings across multiple business divisions. This decentralized architectural design accelerates feature delivery cycles while isolating cascading failures from impacting mission-critical customer operations.",
         "decon struck the monolithic surface into loosely coupled event consumers connected threw calf car topics. Dee coupling these a sink cronus pipe lanes ensures that background inventory up dates never block user cheque outs during flash sales. Father more, partitioned consumers scale horizontally across notes as message volume expands. Engineer ring teams can deploy individual micro service updates independently without schedule in coordination meetings across multiple business divisions. This Dee centralized architectural design accelerates feature delivery cycles while isolate in cascading failures from impact in mission critical customer operations.")
    ],

    "Mechanism 2: Domain Jargon, CLI & Proper Noun Substitution": [
        # Short 11 (11 words)
        ("Run kubectl get pods to check if the Kubernetes daemonset crashed.",
         "run cube control get pots to check if the coober net ease demon set crashed."),
        # Short 12 (12 words)
        ("We fine-tuned the Llama model with LoRA adapters and quantized it to AWQ.",
         "we fine tuned the lama model with laura adapters and quant eyes it to awe cue."),
        # Short 13 (10 words)
        ("Switch the FastAPI backend to Pydantic v2 and Uvicorn workers.",
         "switch the fast a p i backend to pie dantic V 2 and you be corn workers."),
        # Medium 14 (30 words)
        ("Check syslog and journalctl because the systemd nginx unit failed to bind. Inspect the error log under var log to determine if port eighty is already in use by another daemon.",
         "check sis log and journal control because the system D engine X unit failed two mind. Inspect the error log under bar log to determine if port 80 is all ready in use by an other demon."),
        # Medium 15 (29 words)
        ("Our PostgreSQL cluster uses pgBouncer for connection pooling and Redis for caching. Session state expires after thirty minutes unless refreshed by active web socket connections from client browsers.",
         "hour post gres Q L cluster uses P G bouncer four connection pulling and red is for cashing. Session state expires after 30 minutes and less refreshed by active web socket connections from client browsers."),
        # Medium 16 (27 words)
        ("Compile the ONNX graph with TensorRT to maximize CUDA kernel occupancy. Lower precision FP16 kernels deliver substantial speedups without sacrificing model generation quality across benchmark tests.",
         "come pile the on ix graph with ten sore R T to maximize could a colonel occupancy. Lower precision FP16 colonels deliver substantial speed ups without sacrifice in model generation quality across benchmark tests."),
        # Medium 17 (26 words)
        ("The patient exhibited mild tachycardia and orthostatic hypotension after the dose. Administer intravenous fluids immediately and monitor cardiac telemetry every fifteen minutes until vital signs stabilize.",
         "the patience exhibited mild tacky cardia and ortho static high po tension after the those. Administer intra venous fluids immediately and monitor cardiac tell emetry every 15 minutes and till vital signs stabilize."),
        # Long 18 (78 words)
        ("Calculate EBITDA margins and amortize the capital expenditure over five quarters. The finance committee requested detailed depreciation schedules for all newly acquired datacenter hardware assets. If projected operating cash flow remains positive through December, leadership will approve the expansion into additional regional colocation facilities. Ensure all audit trail workbooks conform strictly to international accounting guidelines before final executive review. Independent external auditors will inspect our balance sheet valuations prior to submitting statutory filings to the securities commission.",
         "calculate he bit da margins and a more ties the capital ex spend a sure over 5th quarters. The fine ants committee requested detailed depreciation schedules for all newly acquired day to center hard ware assets. If projected operating cash flow remains positive threw December, leader ship will a prove the expansion into additional regional coal location facilities. Ensure all audit trail work books conform strictly to inter national a count in guidelines before final executive review. Independent external odd eaters will in spect hour balance sheet value a shuns prior to submitting statutory file inks to the securities commission."),
        # Long 19 (79 words)
        ("Deglaze the stainless pan with balsamic vinegar and fold in the mascarpone cheese. Simmer the reduction over medium-low heat until the sauce coats the back of a wooden spoon. Garnish with chopped fresh tarragon and toasted pine nuts right before serving the pasta course to guests. This delicate emulsion separates if exposed to direct boiling temperatures, so remove the skillet from heat promptly. Pair the completed dish with a chilled dry white wine from the northern hills.",
         "the glaze the stain less pan with ball samic vinegar and fold in the mass car pony cheese. Simmer the re duction over medium low heat until the sauce coats the back of a wooden spoon. Garnish with chopped fresh tear a gone and toasted pine nuts write before serve in the pasta coarse to guests. This delicate a mull shun separates if exposed to direct boil in temperatures, sew remove the skill it from heat promptly. Pear the completed dish with a chilled dry white whine from the northern heels."),
        # Long 20 (78 words)
        ("Use tmux or Neovim over SSH when debugging headless Debian containers across remote clusters. Detachable terminal sessions preserve your active shell environment even if transient network disconnects drop your secure connection. Installing persistent terminal multiplexers on bastion hosts allows team members to pair-program on production incidents in real time without sharing credential keys directly. Furthermore, session logs can be piped into persistent storage volumes to preserve diagnostic traces for post-incident root cause analysis meetings.",
         "use tea mux or neo vim over S S H when the bugging head less debbie in containers across remote clusters. Detachable terminal sessions pre serve your active shell environment even if transient network disconnects drop your secure connection. In stall in persistent terminal multi plexers on bastion hosts allows team members to pear program on production incidents in real time without share in credential peace directly. Father more, session logs can be piped into persistent storage volumes to pre serve diagnostic traces for post incident root cause analysis meetings.")
    ],

    "Mechanism 3: Unstressed Function-Word & Inflection Shifts": [
        # Short 21 (10 words)
        ("The permissions were configured by our security team on Tuesday.",
         "the permissions were configured buy hour security team in choose day."),
        # Short 22 (11 words)
        ("Wait until all background processes have finished before unmounting the volume.",
         "weight and till all background processes have finished before unmounting the volume."),
        # Short 23 (14 words)
        ("We are going to need a larger buffer if the packets arrive out of order.",
         "we're gonna need a larger tough her if the packet arrive out a border."),
        # Medium 24 (25 words)
        ("Could you have deployed the hotfix to staging without triggering an alert? The continuous integration pipeline failed on the unit test stage due to missing environment secrets.",
         "could of deployed the hot fix to stage in without triggering an alert? The continuous integration pipe lane failed on the unit test stage do to miss in in vironment secrets."),
        # Medium 25 (26 words)
        ("Several environment variables were overridden by the local configuration file. This caused the database connector to select the default staging host instead of the production replica.",
         "several in vironment variables were over ridden buy the local configure ration file. This caused the day to base connector to select the default staging host in stead of the production replica."),
        # Medium 26 (28 words)
        ("They should have verified whether the SSL certificates had expired before the migration. Renewing credentials during peak business hours introduced unexpected handshake latency for active mobile app users.",
         "they should of verified weather the S S L certificates had expired before the my gration. Renewing credentials during peek business hours introduced unexpected handshake late in see for active mobile app users."),
        # Medium 27 (27 words)
        ("Bind the socket to all interfaces so internal containers can reach it. Leaving the listener bound to localhost blocks incoming health checks from the external gateway router.",
         "find the socked too all inner faces so internal containers can reach it. Leaving the listened bound to vocal host blocks incoming health checks from the external gait way router."),
        # Long 28 (78 words)
        ("Most of the latency comes from serializing large nested JSON arrays inside client responses. Our benchmarking suite revealed that converting raw database tuples into structured domain models takes twelve milliseconds per request. Migrating the transport layer to Protocol Buffers with compiled schemas eliminates serialization bottlenecks and shrinks network payload size by sixty percent across distributed RPC services. Adopting binary serialization formats also lowers garbage collector CPU utilization on memory-constrained compute instances throughout heavy sustained load periods.",
         "most a the late in see comes from cereal izing large nest it jason a raise in side client responses. Hour bench mark in sweet revealed that convert in raw day to base two pulls into structured domain models takes 12 milliseconds per request. Migrate in the transport layer to Protocol Buffers with come piled schemas eliminates cereal ization bottle necks and shrinks net work pay load size buy 60 percent across distributed R P C services. Adopt in binary serialization formats also lowers garbage collector C P U utilization on memory constrained compute instances threw out heavy sustained load periods."),
        # Long 29 (77 words)
        ("Check whether the upstream branch has diverged from our release tag before pushing changes. Rebasing feature branches against main prevents merge conflicts and ensures linear commit history across git trees. If other developers have merged breaking schema modifications, resolve conflicting migration files locally and execute the entire integration test suite before requesting formal pull request approval. Maintaining strict branch hygiene ensures clean bisect runs when investigating production regressions across multiple release tags.",
         "check weather an up stream branch has die verged from hour re release tag before push in changes. Re base in feature branches against main prevents merge conflicts and in sures linear commit history across get trees. If other developers have merit break in ski ma modifications, re solve conflict in my gration files locally and execute the entire in tegration test sweet before request in formal pull request a pro val. Maintain in strict branch hygiene in sures clean bisect runs when in vestigating production regressions across multiple re release tags."),
        # Long 30 (77 words)
        ("All deprecated endpoints will be removed in the next major version scheduled for release. Client engineering teams have sixty days to upgrade their mobile client SDKs to use modern GraphQL queries. Backward-compatible fallback endpoints will remain operational during the migration window, but logging monitors will flag remaining legacy API traffic to assist with customer outreach campaigns. Maintaining outdated interface contracts inflates operational maintenance overhead and slows down feature velocity across all backend services.",
         "all debt per cated end points will be re moved in the neck major version sked jewel for re lease. Client engineer in teams have 60 days to up grade their mobile client S D Ks to use modern graph Q L queries. Back ward compatible fall back end points will re main operational during the my gration window, but log in monitors will flag re main in legacy A P I traffic to a sist with customer out reach campaigns. Maintain in out dated interface contracts in flates operational maintenance overhead and slows drown feature velocity across all back end services.")
    ],

    "Mechanism 4: Spoken Punctuation, Code, Paths, Flags, Numbers": [
        # Short 31 (8 words)
        ("Edit `/etc/nginx/nginx.conf` and set `worker_processes` to `auto`.",
         "edit etc nginx nginx conf and set worker under score process is to ought to."),
        # Short 32 (8 words)
        ("Run `python3 -m venv .venv` and then source `.venv/bin/activate`.",
         "run python 3 dash M venv dot venv and then sauce dot venv slash bin slash activate."),
        # Short 33 (10 words)
        ("The service listens on `127.0.0.1:8080` and writes logs to `/var/log/app.log`.",
         "the surface listens on 127 dot 0 dot 0 dot 1 colon 8080 and rights logs too var slash log slash app dot log."),
        # Medium 34 (26 words)
        ("Pass `--max-seq-len 4096` and `--learning-rate 2e-5` to the training script. Training without explicit sequence limits leads to out-of-memory errors on GPU worker nodes during backward passes.",
         "pass dash dash max seq len 4096 and dash dash tray ning rate 2 E minus 5 to the training script. Tray ning without explicit sequence limits leads to out of memory errors on GPU worker notes during backward passes."),
        # Medium 35 (24 words)
        ("Export `CUDA_VISIBLE_DEVICES=0,1` before launching `train_sft.py`. Restricting the visible device list prevents child processes from competing for primary GPU memory on shared training hosts.",
         "export cuda under score visible devices equals 0 comma 1 before launch in train S F T dot pie. Restrict in the visible device list prevents child processes from compete in for primary GPU memory on shared tray ning hosts."),
        # Medium 36 (24 words)
        ("Commit `a7f3c91` fixed the memory leak in `src/utils/tokenizer.rs`. Rust compiler warnings identified an unreleased buffer slice inside the tokenization loop during streaming batch decoding.",
         "come it A 7 F 3 C 9 1 fixed the memory leek in source slash utils slash token izer dot R S. Rust come piler warnings identified an unreleased buffer slice inside the token eye zation loop during stream in batch de code in."),
        # Medium 37 (26 words)
        ("The invoice total is $1,450.75, due by 17:30 UTC on Friday. Remit payment to our corporate checking account to avoid late assessment penalties on next month's billing cycle statement.",
         "the in voice total is 1,450 dollars and 75 cents do buy 17 30 U T C on friday. Pay meant to hour corporate cheque in a count to a void late assess meant penalties on neck month billing cycle statement."),
        # Long 38 (76 words)
        ("Use `chmod +x scripts/deploy.sh` and run `grep -rn \"ERROR\" logs/` to inspect startup traces. The container entrypoint script expects executable permissions before initializing daemon workers. If logging demonstrates failed database migrations, check environment flags inside `helm/values.yaml` before executing a cluster rollback command to restore previous container revisions. Always archive diagnostic stack traces before restarting containers so that engineers can correlate application error codes with underlying infrastructure events.",
         "use chmod plus X scripts slash the ploy dot S H and run grip dash R N quote error unquote logs slash to in spect startup traces. The container entry point script expects executable permissions before initializing demon workers. If logging demonstrates failed day to base migrations, check environment flags in side helm slash values dot yaml before executing a cluster roll back command to restore previous container revisions. Always archive diagnostic stack traces before restarting containers sew that engineers can correlate application error codes with underlying infrastructure events."),
        # Long 39 (77 words)
        ("Set `temperature=0.7` and `top_p=0.95` inside `config.yaml` to improve output diversity. High temperature settings produce creative responses but increase hallucination risks on factual domain queries. We recommend evaluating candidate generation checkpoints against our standardized gold test benchmark before deploying modified inference configurations to production endpoints. Furthermore, logging token log-probabilities helps detect degraded decoding trajectories before end users observe corrupted or nonsensical model completions.",
         "set temperature equals 0 point 7 and top under score P equals 0 point 95 inside config dot yaml to im prove output diversity. High temperature settings produce creative responses but increase hallucination risks on factual domain queries. We recommend evaluating candidate generation checkpoints against hour standardized gold test benchmark before deploying modified in ference configure rations to production endpoints. Father more, logging token log probabilities helps detect degraded decoding trajectories before end users observe corrupted or non sensical model completions."),
        # Long 40 (77 words)
        ("Send a POST request to `https://api.internal.io/v1/embeddings` with your bearer token attached in headers. The API endpoint accepts batched text inputs and returns dense vector representations for semantic search indexation. Requests exceeding eight thousand input tokens return HTTP 413 payload too large errors, so chunk incoming documents locally before triggering remote batch inference calls. Inspect the response payload to verify that returned vector dimensions match downstream similarity search expectations.",
         "send a post request too https colon slash slash api dot internal dot I O slash V 1 slash in beddings with your bare her token attached in headers. The A P I endpoint accepts badge text inputs and returns dense vector representations for semantic search indexation. Requests exceeding 8,000 in put tokens return HTTP 413 payload too large errors, sew chunk incoming documents locally before triggering remote batch in ference calls. Inspect the response payload to verify that returned vector dimensions match down stream similarity search expectations.")
    ],

    "Mechanism 5: Clause & Sentence Boundary Drift": [
        # Short 41 (13 words)
        ("Stop the container first. If it hangs for ten seconds, send a SIGKILL signal.",
         "stop the container first if it hangs four 10 seconds. Send the sick kill single."),
        # Short 42 (11 words)
        ("The migration failed halfway through. Roll back the schema changes immediately.",
         "the my gration failed half way threw roll back the ski ma changes. Immediately."),
        # Short 43 (13 words)
        ("First, verify the checksum of the tarball. Then extract it into the opt directory.",
         "first verify the check some of the tar bawl then ex tract it. Into the opt directory."),
        # Medium 44 (27 words)
        ("Latency spiked on node three. However, CPU utilization stayed below forty percent. Further investigation showed that network socket saturation throttled incoming packet processing across the interface.",
         "late in see spiked on known 3 how ever. C P U you till ization stayed be low 40 per cent. Father in vestigation showed that net work socket saturation throttled in come in packet tray ning across the inner face."),
        # Medium 45 (27 words)
        ("Do not merge this pull request yet. The integration tests are still failing on CI. Several unit tests expect updated mock fixtures matching the new database schema migrations.",
         "due not merch this pull request yet the in tegration test are still. Failing on see eye. Several unit tests expect updated mock fixtures matching the knew day to base ski ma my grations."),
        # Medium 46 (27 words)
        ("Cache invalidation is tricky. Stale entries can persist for several minutes after updates. Ensure your cache keys include a version prefix so deployments immediately invalidate outdated serialized models.",
         "cash in validation is tricky. Stale in trees can persist four several minutes after updates. Ensure your cash keys include a version prefix sew deploy meants immediately invalidate outdated cereal ized models."),
        # Medium 47 (26 words)
        ("Check the power supply voltage. A loose ground wire causes intermittent hardware reboots. Verify that all terminal screws are torqued down securely before reconnecting the primary circuit breaker.",
         "check the power supply volt age a loss ground wire. Causes inner mittent hard ware re boots. Very fie that all terminal screws are talked down securely before reconnecting the prime mary circuit breaker."),
        # Long 48 (76 words)
        ("Close the file descriptor inside the finally block. Otherwise, the process leaks handles under heavy load. Operating system limits restrict each worker process to one thousand open descriptors. When connections accumulate without being garbage collected, subsequent socket open calls fail with resource unavailable exceptions and crash the container instance. Routine audit scripts should inspect proc net tcp periodically to detect lingering file descriptors before connection limits trigger cascading service outages.",
         "clothes the file the scripter inside the final lee block other wise. The process leeks handles under heavy load. Operating system limits restrict each worker process to 1,000 open the scripters. When connections accumulate without being garbage collected, subsequent socked open calls fail with re source un available exceptions and crash the container instance. Route in audit scripts should inspect proc net tcp periodically to detect linger in file descriptors before connection limits trigger cascading surface outages."),
        # Long 49 (77 words)
        ("Our dataset contains ten thousand audio clips. Each clip is sampled at sixteen kilohertz and transcribed manually. Data curators audit individual audio tracks to remove background ambient noise and truncate leading silence periods. These curated training pairs provide clean phonetic supervision for fine-tuning our downstream speech recognition acoustic models. High audio quality in the initial dataset drastically reduces transcription error rates across diverse speaker accents during real-world inference evaluation.",
         "hour data set can tains 10,000 audio clips each clip is. Sampled at 16 killer hurts and trans cribed manually. Day to curators audit individual audio tracks to remove back ground ambient noise and truncate lead in silence periods. These cure eight ed train in pears provide clean phonetic super vision for fine tuning hour drown stream speech recognition acoustic models. High audio quality in the initial dataset drastically reduces transcription error rates across diverse speaker accents during real world in ference evaluation."),
        # Long 50 (76 words)
        ("Enable strict mode in the compiler. It catches uninitialized pointers at build time before deployment. Static analysis checks identify potential null pointer dereferences and concurrent race hazards across shared variables. Fixing these compiler warnings early prevents catastrophic memory corruption bugs during high-concurrency production execution. Furthermore, strict compiler enforcement eliminates entire classes of security vulnerabilities before code merges into the mainline release branch.",
         "in able strict mowed in the compiler it catches. On initialized pointers at billed time before deploy meant. Static analysis checks eye dentify potential null pointer dereferences and concurrent race hazards across shared variables. Fixing these come piler warnings early prevents catastrophic memory corruption bugs during high concurrency production execution. Father more, strict compiler in forcement eliminates entire classes of security vulnerabilities before code merges into the mainline re release branch.")
    ],

    "Mechanism 6: Subtle Homophone & Near-Homophone Swaps": [
        # Short 51 (12 words)
        ("Clear the local cache and check whether the serial port is sending bytes.",
         "clear the vocal cash and check weather the cereal port is send in bites."),
        # Short 52 (11 words)
        ("The principal engineer approved the new routing tier for phase two.",
         "the principle engine ear a proved the knew route in tear four faze two."),
        # Short 53 (12 words)
        ("Parse the source file carefully so you do not miss any syntax errors.",
         "parts the sauce file care fully sew you due not miss any sin tax heirs."),
        # Medium 54 (26 words)
        ("Sarah said to call her assistant before we hire a contractor for the site. The electrical inspection report revealed outdated wiring inside the breaker panel that must be upgraded.",
         "sarah that nicole her assistant before we hire a contractor four the sight. The electrical inspection report revealed out dated wire in in side the break her panel that must be upgraded."),
        # Medium 55 (28 words)
        ("Do three sets of eight squats and pause for two minutes between sets. Proper form prevents lower back strain while building strength through the full range of motion.",
         "due 3 sets with recently squats and paws four two minutes between sets. Proper form prevents lower back strain while tray ning strength threw the full range of motion."),
        # Medium 56 (26 words)
        ("We ordered grilled lamb skewers, whole wheat pita, and a side of tahini. The Mediterranean restaurant marinates the meat with garlic, lemon, and fresh rosemary overnight.",
         "we oar third guild lamb skewers, haul wheat peter and a sighed of to he knee. The Mediterranean restaurant marry nates the meat with garlic, lemon, and fresh rose marry over night."),
        # Medium 57 (26 words)
        ("Wait for the brake pads to cool down before you check the wheel alignment. Worn brake rotors cause vibrations through the steering wheel when stopping from highway speeds.",
         "weight four the break pads two coal down before you check the we'll a line mint. Worn break row tors cause vibrations threw the steer in wheel when stop in from high way speeds."),
        # Long 58 (77 words)
        ("Write a wrapper around the queue so stale messages do not block the main thread. When asynchronous consumer tasks encounter transient database connection timeouts, they should push failed items into a dead-letter exchange. A separate retry worker can re-examine unacknowledged messages after five minutes without halting continuous event ingestion from upstream publishers. Isolating poison-pill messages prevents intermittent message payload errors from cascading across the entire event stream architecture.",
         "right a rapper a round the cue sew tail messages due not flock the mane threat. When asynchronous consumer tasks in counter transient day to base connection time outs, they should push failed items into a dead letter exchange. A separate re try worker can re examine un acknowledged messages after 5 minutes without halt in continuous he vent in gestion from up stream publishers. Isolating poison pill messages prevents intermittent message payload errors from cascading across the entire event stream architecture."),
        # Long 59 (76 words)
        ("Their flight arrived an hour late because of heavy rain near the coast. Severe thunderstorms delayed departures across the entire regional airport hub throughout Friday afternoon. The airline accommodated stranded passengers on Saturday morning connection flights and issued meal vouchers for airport terminal restaurants during the extended delay. Ground crews worked through difficult weather conditions to de-ice wings and inspect aircraft navigation equipment before nightfall.",
         "there flight a rived in our late because of heavy reign near the cost. Severe thunder storms delayed departures across the entire regional air port hub threw out friday afternoon. The airline accommodated stranded passengers on saturday morning connection flights and issued meal vouchers four airport terminal restaurants during the extended delay. Ground crews worked through difficult weather conditions to Dee ice wings and in spect aircraft navigation equipment before night fall."),
        # Long 60 (76 words)
        ("Verify the root cause of the memory leak before rolling out the kernel patch. Profiling production servers under synthetic traffic load revealed uncollected socket buffer allocations inside the network stack driver. Applying the vendor kernel update resolves memory retention and ensures system stability through upcoming peak holiday shopping traffic. Operations teams will monitor memory telemetry graphs around the clock to detect any recurrent memory leaks promptly.",
         "very fie the route cause of the memory leek before rolling out the colonel patch. Profile in production servers under synthetic traffic load revealed uncollected socked buffer allocations in side the network stack driver. Applying the vendor colonel update resolves memory retention and in sures system stability threw upcoming peek holiday shopping traffic. Operations teams will monitor memory telemetry graphs around the clock to detect any re current memory leaks promptly.")
    ]
}

print("Running validation across all 60 candidate samples...")
total = 0
passed = 0
failed = []

for mech, samples in candidates.items():
    print(f"\n=== {mech} ===")
    mech_s, mech_m, mech_l = 0, 0, 0
    for idx, (ref, raw) in enumerate(samples, 1):
        total += 1
        w_ref = len(ref.split())
        tier = "Short" if w_ref <= 25 else ("Medium" if w_ref <= 75 else "Long")
        if tier == "Short": mech_s += 1
        elif tier == "Medium": mech_m += 1
        else: mech_l += 1

        ok, reason, metrics = validate_sample(raw, ref)
        if ok:
            passed += 1
            print(f"  [{idx:02d}] PASS ({tier}, {w_ref:2d}w) | WER: {metrics.get('wer', 0):.1%} | Sim: {metrics.get('char_similarity', 0):.1%}")
        else:
            failed.append((mech, idx, tier, w_ref, reason, metrics, ref, raw))
            print(f"  [{idx:02d}] FAIL ({tier}, {w_ref:2d}w): {reason} | WER: {metrics.get('wer', 0):.1%} | Sim: {metrics.get('char_similarity', 0):.1%}")
    print(f"  Distribution: {mech_s} Short, {mech_m} Medium, {mech_l} Long")

print(f"\n==========================================")
print(f"Total: {total}, Passed: {passed}, Failed: {len(failed)}")
if failed:
    print(f"\nFailures Detail:")
    for mech, idx, tier, w_ref, reason, metrics, ref, raw in failed:
        print(f"\n[{mech} #{idx}] ({tier}, {w_ref}w): {reason}")
        print(f"  Ref: {ref}")
        print(f"  Raw: {raw}")
        print(f"  Metrics: {metrics}")
