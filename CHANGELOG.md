# Changelog

Release notes are grouped into New, Updated and Fixed, based on Git history
since the previous version. Historical release boundaries and dates come from
plugin version changes in Git. Version-only release commits are omitted.

## 1.19.3 (2026-12-23)

### New

* **review-code:** require explicit invocation and protect the progress display ([#244](https://github.com/ioncache/ioncache-ai-tools/issues/244)) ([a20150c](https://github.com/ioncache/ioncache-ai-tools/commit/a20150c1f28b0f3f7bd77433f9875504e722d2d9))

### Updated

* None.

### Fixed

* None.

## 1.19.2 (2026-12-22)

### New

* **worktree:** add a worktreeDirectory setting that constrains where worktrees are created ([#242](https://github.com/ioncache/ioncache-ai-tools/issues/242)) ([26f9853](https://github.com/ioncache/ioncache-ai-tools/commit/26f985347da6f8f47a57151b3ef0b15fdf6e8555))

### Updated

* remove retired hooks and legacy compatibility code ([#243](https://github.com/ioncache/ioncache-ai-tools/issues/243)) ([2188310](https://github.com/ioncache/ioncache-ai-tools/commit/218831042291dae8cbf1a4082805da64814cb981))

### Fixed

* None.

## 1.19.1 (2026-12-19)

### New

* **context-handoff:** record what each check ran against, plus files, links and failed attempts ([#233](https://github.com/ioncache/ioncache-ai-tools/issues/233)) ([5a591f6](https://github.com/ioncache/ioncache-ai-tools/commit/5a591f65a750cd1ef4d6c947ae06801a3efa1692))
* **investigate:** answer first, read history for why-questions, label inferences ([#234](https://github.com/ioncache/ioncache-ai-tools/issues/234)) ([a72b421](https://github.com/ioncache/ioncache-ai-tools/commit/a72b421cc589fd09a9ae708b7a4e9e2d20b0d578))
* **review:** flag forwarding layers, synced state, branch chains and hand-kept copies ([#237](https://github.com/ioncache/ioncache-ai-tools/issues/237)) ([03ec491](https://github.com/ioncache/ioncache-ai-tools/commit/03ec4910c19258be104cedd1e9efea30d28318b9))
* **review:** vet measured numbers a change relies on ([#239](https://github.com/ioncache/ioncache-ai-tools/issues/239)) ([6693c86](https://github.com/ioncache/ioncache-ai-tools/commit/6693c8600086229094f3d7e5342104dce23b507c))
* **skills:** consider reruns, concurrent writers and alternative shapes ([#238](https://github.com/ioncache/ioncache-ai-tools/issues/238)) ([97222e8](https://github.com/ioncache/ioncache-ai-tools/commit/97222e8d8cda09981635d5bd9fc3ed01578b9508))
* **skills:** fix the producer, not the symptom, and order bug-fix evidence ([#232](https://github.com/ioncache/ioncache-ai-tools/issues/232)) ([60de742](https://github.com/ioncache/ioncache-ai-tools/commit/60de7426053862856de4f683c652bf6ef36b20e8))
* **skills:** follow couplings a symbol search misses ([#236](https://github.com/ioncache/ioncache-ai-tools/issues/236)) ([e905883](https://github.com/ioncache/ioncache-ai-tools/commit/e9058837ad04b030f2fb27d7aa9deefa54a7fd3d))
* **skills:** remove what a change orphans ([#235](https://github.com/ioncache/ioncache-ai-tools/issues/235)) ([44b20ea](https://github.com/ioncache/ioncache-ai-tools/commit/44b20eac56ef6bcb61cdc307a168617ce7c2e92c))
* **write-pr-descriptions:** cover alternatives, user-visible impact and limits ([#240](https://github.com/ioncache/ioncache-ai-tools/issues/240)) ([17ce597](https://github.com/ioncache/ioncache-ai-tools/commit/17ce5970a54a51a7be4253fc2b0b39df0ecd2213))

### Updated

* None.

### Fixed

* **review:** show each running worker's role and focus in review progress ([#241](https://github.com/ioncache/ioncache-ai-tools/issues/241)) ([ab43ec0](https://github.com/ioncache/ioncache-ai-tools/commit/ab43ec0bc8f635034980af2c2b083c7f138513f4))

## 1.19.0 (2026-12-19)

### New

* **development:** show role-relative elapsed time in watch stall notices ([#230](https://github.com/ioncache/ioncache-ai-tools/issues/230)) ([92f8127](https://github.com/ioncache/ioncache-ai-tools/commit/92f81271212c0c4ac2408e51fb0272c4f468a00b))
* **skills:** add human-writing skill and remove the em-dash hook ([#231](https://github.com/ioncache/ioncache-ai-tools/issues/231)) ([6e12ecc](https://github.com/ioncache/ioncache-ai-tools/commit/6e12ecc8c22fc93bcae9797064036bf1e0afac26))

### Updated

* None.

### Fixed

* None.

## 1.18.4 (2026-12-16)

### New

* **audit:** reject narrative verification that contradicts the ledger ([#229](https://github.com/ioncache/ioncache-ai-tools/issues/229)) ([464c867](https://github.com/ioncache/ioncache-ai-tools/commit/464c8673a4d1250a98673cab936114810e311caf))
* **review:** record failing-before evidence for correctness fixes ([#225](https://github.com/ioncache/ioncache-ai-tools/issues/225)) ([ed999b1](https://github.com/ioncache/ioncache-ai-tools/commit/ed999b16f76c83c9fe96f52c9cdd0beaf61449fb))
* **review:** remove a failed attempt's own edits before the next fix ([#226](https://github.com/ioncache/ioncache-ai-tools/issues/226)) ([7336cdc](https://github.com/ioncache/ioncache-ai-tools/commit/7336cdc2b33bede89f1f260def404371cbf38d47))

### Updated

* None.

### Fixed

* **review:** put the review-code trigger first and add skill metadata ([#227](https://github.com/ioncache/ioncache-ai-tools/issues/227)) ([3722bbd](https://github.com/ioncache/ioncache-ai-tools/commit/3722bbdfe3c89fcfdf073978307e7132581c4e4c))
* **review:** record a check that ran nothing as unavailable, not passed ([#224](https://github.com/ioncache/ioncache-ai-tools/issues/224)) ([e8a4dd0](https://github.com/ioncache/ioncache-ai-tools/commit/e8a4dd0058ad57db38865bb962c353ea927eaa44))
* **skills:** put triggers first and fix skill metadata and false-positive wording ([#228](https://github.com/ioncache/ioncache-ai-tools/issues/228)) ([5005c35](https://github.com/ioncache/ioncache-ai-tools/commit/5005c35fd1b87212db45a9fc9e66ee946f05e6e8))

## 1.18.3 (2026-12-15)

### New

* None.

### Updated

* None.

### Fixed

* **review:** always report recorded findings when no merge runs ([#222](https://github.com/ioncache/ioncache-ai-tools/issues/222)) ([aaeb50d](https://github.com/ioncache/ioncache-ai-tools/commit/aaeb50d50fe446b61547517872bcbf27ffc20052))

## 1.18.2 (2026-12-15)

### New

* **review:** add a --model flag that sets the model for every role ([#223](https://github.com/ioncache/ioncache-ai-tools/issues/223)) ([092fc8b](https://github.com/ioncache/ioncache-ai-tools/commit/092fc8b815d9d5d54eb969dcba8a88d55dbd31c3))

### Updated

* None.

### Fixed

* **review:** detect repeated failed fix attempts and re-validate ([#221](https://github.com/ioncache/ioncache-ai-tools/issues/221)) ([f6a6eb2](https://github.com/ioncache/ioncache-ai-tools/commit/f6a6eb2ff1bd3f11695d68c4cbf88a6b0d072d5f))

## 1.18.1 (2026-12-15)

### New

* None.

### Updated

* None.

### Fixed

* **docs-cache:** accept summaries above the word target up to a hard cap ([#220](https://github.com/ioncache/ioncache-ai-tools/issues/220)) ([47d8d33](https://github.com/ioncache/ioncache-ai-tools/commit/47d8d330ea70108b0028e4548d2e9436209ecbc0))

## 1.18.0 (2026-12-15)

### New

* **review:** add core and solo review depths and an effort flag ([#219](https://github.com/ioncache/ioncache-ai-tools/issues/219)) ([5cec57b](https://github.com/ioncache/ioncache-ai-tools/commit/5cec57bdcf3ad1720318ac25e1606ae012d32697))

### Updated

* None.

### Fixed

* None.

## 1.17.3 (2026-12-14)

### New

* **review:** show readable multi-line review progress with run times ([#218](https://github.com/ioncache/ioncache-ai-tools/issues/218)) ([78892bd](https://github.com/ioncache/ioncache-ai-tools/commit/78892bd17ad7f8999286da46e10fbfa9f53b1125))

### Updated

* None.

### Fixed

* None.

## 1.17.2 (2026-12-14)

### New

* **review:** post a finished PR review's comments later, optionally excluding findings ([#216](https://github.com/ioncache/ioncache-ai-tools/issues/216)) ([47af67c](https://github.com/ioncache/ioncache-ai-tools/commit/47af67c568694fd7aac562ed161d6d6cbd035b82))

### Updated

* small prompt changes ([b3e18b9](https://github.com/ioncache/ioncache-ai-tools/commit/b3e18b9bd20f5f287d5ffa064ad1668686ada28e))

### Fixed

* **hooks:** stop repeating static guidance on Claude prompts ([#217](https://github.com/ioncache/ioncache-ai-tools/issues/217)) ([dc058f0](https://github.com/ioncache/ioncache-ai-tools/commit/dc058f09b8fef4c62f998a7126d1f439e399a3df))

## 1.17.1 (2026-12-14)

### New

* None.

### Updated

* **review:** remove JSDoc compatibility code and leftover references ([#215](https://github.com/ioncache/ioncache-ai-tools/issues/215)) ([85950d5](https://github.com/ioncache/ioncache-ai-tools/commit/85950d57a6a747a1ad26577b67bf8e72d7fbd469))

### Fixed

* None.

## 1.17.0 (2026-12-13)

### New

* None.

### Updated

* **review:** drop the JSDoc category and give documentation one owner ([#214](https://github.com/ioncache/ioncache-ai-tools/issues/214)) ([c61b94d](https://github.com/ioncache/ioncache-ai-tools/commit/c61b94d4358a4aedf97f9b3cbe14a426f7f4f73a))
* **skills:** drop dated emphasis and process script from skill guidance ([#213](https://github.com/ioncache/ioncache-ai-tools/issues/213)) ([0c67a12](https://github.com/ioncache/ioncache-ai-tools/commit/0c67a1230c465935ce0e051c4d5f01976c86cbcc))

### Fixed

* **copilot:** limit review alias to Copilot ([#212](https://github.com/ioncache/ioncache-ai-tools/issues/212)) ([99e3cbe](https://github.com/ioncache/ioncache-ai-tools/commit/99e3cbea041f3f24f17b5ee16e169ed987cfe279))

## 1.16.10 (2026-12-10)

### New

* None.

### Updated

* None.

### Fixed

* **copilot:** add fallback for review skill name collisions ([#211](https://github.com/ioncache/ioncache-ai-tools/issues/211)) ([07a5eca](https://github.com/ioncache/ioncache-ai-tools/commit/07a5eca7cf485dfb321e99866741b61272aadb69))

## 1.16.9 (2026-12-10)

### New

* None.

### Updated

* restore em-dash replacement examples ([#166](https://github.com/ioncache/ioncache-ai-tools/issues/166)) ([6639bc9](https://github.com/ioncache/ioncache-ai-tools/commit/6639bc90efa1e4ec85a01128de5b3f0456c9196e)), closes [#107](https://github.com/ioncache/ioncache-ai-tools/issues/107)
* **review:** check suppressions and resolved dependency behavior ([#172](https://github.com/ioncache/ioncache-ai-tools/issues/172)) ([f21b4ca](https://github.com/ioncache/ioncache-ai-tools/commit/f21b4cafac1b70eca7164b16e05a197f69de40f1)), closes [#112](https://github.com/ioncache/ioncache-ai-tools/issues/112)
* **testing:** protect assertions of observable behavior ([#171](https://github.com/ioncache/ioncache-ai-tools/issues/171)) ([ed6f044](https://github.com/ioncache/ioncache-ai-tools/commit/ed6f044b84bf205565f9be3cfb4d07032f253b85)), closes [#108](https://github.com/ioncache/ioncache-ai-tools/issues/108)

### Fixed

* **review:** send PR comment bodies as JSON payloads ([#170](https://github.com/ioncache/ioncache-ai-tools/issues/170)) ([e8a3fa5](https://github.com/ioncache/ioncache-ai-tools/commit/e8a3fa58c9e991db6b19e3d734ad1c03f139f524)), closes [#110](https://github.com/ioncache/ioncache-ai-tools/issues/110)
* **review:** triage complete PR comment threads ([#169](https://github.com/ioncache/ioncache-ai-tools/issues/169)) ([5fc5851](https://github.com/ioncache/ioncache-ai-tools/commit/5fc585151903fa7aa9a4aa809c1ff6dcb9f4753f)), closes [#109](https://github.com/ioncache/ioncache-ai-tools/issues/109)
* **triage:** bound retries and defer behavior changes ([#168](https://github.com/ioncache/ioncache-ai-tools/issues/168)) ([8abd0e3](https://github.com/ioncache/ioncache-ai-tools/commit/8abd0e31a6e98991adec166a608a31cb03503705)), closes [#111](https://github.com/ioncache/ioncache-ai-tools/issues/111)

## 1.16.8 (2026-12-10)

### New

* None.

### Updated

* **dependabot:** check local patches and overrides ([#173](https://github.com/ioncache/ioncache-ai-tools/issues/173)) ([dbba1b6](https://github.com/ioncache/ioncache-ai-tools/commit/dbba1b6eac076e88b0d0f971776e78f7f78c14ae)), closes [#113](https://github.com/ioncache/ioncache-ai-tools/issues/113)

### Fixed

* allow read-only question research in Claude subagents ([#210](https://github.com/ioncache/ioncache-ai-tools/issues/210)) ([70c4cc4](https://github.com/ioncache/ioncache-ai-tools/commit/70c4cc4523c5d5a65562e054c517ffe97e13f997))

## 1.16.7 (2026-12-09)

### New

* **deps:** pin npm review inventories and checkpoints ([#198](https://github.com/ioncache/ioncache-ai-tools/issues/198)) ([be290f7](https://github.com/ioncache/ioncache-ai-tools/commit/be290f791adae06ca85a2d7729a6718f6c749fee))
* **deps:** run pinned paired checks and render review coverage ([#200](https://github.com/ioncache/ioncache-ai-tools/issues/200)) ([d01742b](https://github.com/ioncache/ioncache-ai-tools/commit/d01742bce9f0f61823153fcd94479a93a97fe185))
* **deps:** verify npm artifacts and release evidence ([#199](https://github.com/ioncache/ioncache-ai-tools/issues/199)) ([420280c](https://github.com/ioncache/ioncache-ai-tools/commit/420280c30c3ab44c2f6e8d72fece07e5c19af4af))
* **development:** collect mechanical preflight evidence ([#207](https://github.com/ioncache/ioncache-ai-tools/issues/207)) ([db72fb8](https://github.com/ioncache/ioncache-ai-tools/commit/db72fb804e9bfa78ede6323993a7c56f2e694cb6))
* **development:** commit owned verified snapshots ([#208](https://github.com/ioncache/ioncache-ai-tools/issues/208)) ([62dc964](https://github.com/ioncache/ioncache-ai-tools/commit/62dc96426dcdaa6d33fb8d6b1ab4bb5db222c502))
* **development:** publish owned pull requests through scoped operations ([#202](https://github.com/ioncache/ioncache-ai-tools/issues/202)) ([8768f5d](https://github.com/ioncache/ioncache-ai-tools/commit/8768f5d69bf83a55cfdadd78b184edac6255e581))
* **development:** reconcile follow-up issue publication receipts ([#209](https://github.com/ioncache/ioncache-ai-tools/issues/209)) ([8e9c6e6](https://github.com/ioncache/ioncache-ai-tools/commit/8e9c6e62dde1f778ecb6c9ffea36efed48906313))
* **handoff:** render provenance-bound context handoffs ([#205](https://github.com/ioncache/ioncache-ai-tools/issues/205)) ([4f93b33](https://github.com/ioncache/ioncache-ai-tools/commit/4f93b33b7757970f88946d060056c976babce258))
* **prompt:** render the Markdown envelope deterministically ([#206](https://github.com/ioncache/ioncache-ai-tools/issues/206)) ([089d2dd](https://github.com/ioncache/ioncache-ai-tools/commit/089d2ddd8f05ed7a51487781f85f5c256b1c9ba8))
* **pr:** preserve templates and scoped description edits ([#197](https://github.com/ioncache/ioncache-ai-tools/issues/197)) ([e90d34e](https://github.com/ioncache/ioncache-ai-tools/commit/e90d34edf4c671f7f37448a0c3edbc5fddbd106c))
* **review:** add scoped PR comment operations ([#194](https://github.com/ioncache/ioncache-ai-tools/issues/194)) ([2e52e74](https://github.com/ioncache/ioncache-ai-tools/commit/2e52e74be63c854dacd3821a041250a46a98dda6))
* **review:** collect and render PR feedback deterministically ([#192](https://github.com/ioncache/ioncache-ai-tools/issues/192)) ([f986b4a](https://github.com/ioncache/ioncache-ai-tools/commit/f986b4a564ae98de04d6ec414bd69917da53b02f))
* **review:** derive source-language evidence during setup ([#193](https://github.com/ioncache/ioncache-ai-tools/issues/193)) ([8d12637](https://github.com/ioncache/ioncache-ai-tools/commit/8d1263724dee39ede2ecbaa1467faa2c8b1fc221))
* **review:** import retained handbacks into the fix ledger ([#195](https://github.com/ioncache/ioncache-ai-tools/issues/195)) ([ba36393](https://github.com/ioncache/ioncache-ai-tools/commit/ba3639352b55ea78ae1c921ca85026035d3d3f61))
* **review:** persist triage rounds and stopping decisions ([#196](https://github.com/ioncache/ioncache-ai-tools/issues/196)) ([658ed8d](https://github.com/ioncache/ioncache-ai-tools/commit/658ed8d2b6d61cc915dd76b0b6d32ac0e7e19fa2))
* **triage:** capture and compare diagnostic evidence ([#204](https://github.com/ioncache/ioncache-ai-tools/issues/204)) ([4ea4adf](https://github.com/ioncache/ioncache-ai-tools/commit/4ea4adf5438f7eace75285ec83d997955a59ba32))

### Updated

* None.

### Fixed

* **review:** make executable checks opt-in ([#167](https://github.com/ioncache/ioncache-ai-tools/issues/167)) ([7fa61b0](https://github.com/ioncache/ioncache-ai-tools/commit/7fa61b0714427bbf21fc683a8f193e7a8e8d3880))
* **review:** resume PR reviews and publish without checkout ([#174](https://github.com/ioncache/ioncache-ai-tools/issues/174)) ([63d2981](https://github.com/ioncache/ioncache-ai-tools/commit/63d29812e79c09df1fd3d0ad2a84bfbb3aa921b1))

## 1.16.6 (2026-12-06)

### New

* None.

### Updated

* focus JSDoc guidance on contract accuracy ([#164](https://github.com/ioncache/ioncache-ai-tools/issues/164)) ([62a3177](https://github.com/ioncache/ioncache-ai-tools/commit/62a3177d8304ba8cd313eab43aa74b156b2b9e18))

### Fixed

* **review:** honor configured subagent models ([#165](https://github.com/ioncache/ioncache-ai-tools/issues/165)) ([3b1f9b1](https://github.com/ioncache/ioncache-ai-tools/commit/3b1f9b103b37d7fa03f93267666ea8e7819834fe))

## 1.16.5 (2026-12-06)

### New

* evaluate review discovery and assessment offline ([#152](https://github.com/ioncache/ioncache-ai-tools/issues/152)) ([28c3316](https://github.com/ioncache/ioncache-ai-tools/commit/28c3316c3c8ed1abb8a500e77e8ab08a6dd914d3))
* finish interrupted reviews and preserve replanned work ([#157](https://github.com/ioncache/ioncache-ai-tools/issues/157)) ([a9fe4af](https://github.com/ioncache/ioncache-ai-tools/commit/a9fe4af7f6d9ce0eaa1ba1b5b018e8115d45875a))
* isolate worker scratch and recover contaminated review categories ([#155](https://github.com/ioncache/ioncache-ai-tools/issues/155)) ([e946124](https://github.com/ioncache/ioncache-ai-tools/commit/e9461244d153e14db58bd762a7debf29db47f88e))
* plan small PRs upfront and use native GitHub stacks ([#156](https://github.com/ioncache/ioncache-ai-tools/issues/156)) ([20c10fe](https://github.com/ioncache/ioncache-ai-tools/commit/20c10febca3d9a11d2441879ffdcf7146205206a))
* show meaningful development progress without monitor noise ([#154](https://github.com/ioncache/ioncache-ai-tools/issues/154)) ([d63952a](https://github.com/ioncache/ioncache-ai-tools/commit/d63952a0524eb775dd64fbbd583fcd595fc46e8a))

### Updated

* **development:** cover model-policy refresh and native publication ([#161](https://github.com/ioncache/ioncache-ai-tools/issues/161)) ([225b3bd](https://github.com/ioncache/ioncache-ai-tools/commit/225b3bd18a1abef81852e918571f1d5f85468057))
* remove review research and evaluation tooling ([#162](https://github.com/ioncache/ioncache-ai-tools/issues/162)) ([ef1ae2b](https://github.com/ioncache/ioncache-ai-tools/commit/ef1ae2b7df785d2e75b82917b0c6c7f57e5b979a))

### Fixed

* **development:** keep controlled-finish evidence and outcomes consistent ([#160](https://github.com/ioncache/ioncache-ai-tools/issues/160)) ([4ee23f1](https://github.com/ioncache/ioncache-ai-tools/commit/4ee23f1ff9536c49365fae7b28fba4fd295cf6a2))
* **development:** reconcile native findings with renewed assessments ([#163](https://github.com/ioncache/ioncache-ai-tools/issues/163)) ([0327273](https://github.com/ioncache/ioncache-ai-tools/commit/03272734848691a6b73d5b6d034f362bea5cc1c3))
* honor configured defaults for development workers ([#159](https://github.com/ioncache/ioncache-ai-tools/issues/159)) ([2487aa3](https://github.com/ioncache/ioncache-ai-tools/commit/2487aa31b6f8b5628279bed729f304719e0b0309))

## 1.16.4 (2026-12-04)

### New

* None.

### Updated

* None.

### Fixed

* avoid duplicate Claude review output and restore phase timings ([#151](https://github.com/ioncache/ioncache-ai-tools/issues/151)) ([ff4b7a8](https://github.com/ioncache/ioncache-ai-tools/commit/ff4b7a8e2a16c3314e742c62b056c34b27c11692))

## 1.16.3 (2026-12-04)

### New

* None.

### Updated

* None.

### Fixed

* show Claude review progress and complete reports ([#150](https://github.com/ioncache/ioncache-ai-tools/issues/150)) ([b521eb2](https://github.com/ioncache/ioncache-ai-tools/commit/b521eb2dd5aa104451c52a953e55a964391469bb))

## 1.16.2 (2026-12-04)

### New

* None.

### Updated

* None.

### Fixed

* recover Claude review execution and report assembly ([#149](https://github.com/ioncache/ioncache-ai-tools/issues/149)) ([c6f52f7](https://github.com/ioncache/ioncache-ai-tools/commit/c6f52f7f0e3b15789f97f2c57ed34417d8ce0ade))

## 1.16.1 (2026-12-04)

### New

* None.

### Updated

* define revision-matched PR 97 evaluation evidence ([#147](https://github.com/ioncache/ioncache-ai-tools/issues/147)) ([9b42cc2](https://github.com/ioncache/ioncache-ai-tools/commit/9b42cc25171a5edaeddddcfc521e67f98ea73170)), references [#183](https://github.com/ioncache/ioncache-ai-tools/issues/183)

### Fixed

* restore Claude review worker execution ([#148](https://github.com/ioncache/ioncache-ai-tools/issues/148)) ([8e10263](https://github.com/ioncache/ioncache-ai-tools/commit/8e10263832535882bc7e05ec89673d822174fb2c))

## 1.16.0 (2026-12-02)

### New

* add experimental Copilot development provider ([#100](https://github.com/ioncache/ioncache-ai-tools/issues/100)) ([b7b5573](https://github.com/ioncache/ioncache-ai-tools/commit/b7b55739b8d320c0b8aa649acc84a884210e70d9))

### Updated

* None.

### Fixed

* assess review reports incrementally ([#97](https://github.com/ioncache/ioncache-ai-tools/issues/97)) ([62c4e04](https://github.com/ioncache/ioncache-ai-tools/commit/62c4e04a0ef0198c3ba24aa0918436cad41e9499))
* avoid repeated review for PR comment wording edits ([#101](https://github.com/ioncache/ioncache-ai-tools/issues/101)) ([d794f0b](https://github.com/ioncache/ioncache-ai-tools/commit/d794f0b16a8e7cf5963c520f56799b92869fa614))
* publish autonomous development drafts before review ([#103](https://github.com/ioncache/ioncache-ai-tools/issues/103)) ([2112c1c](https://github.com/ioncache/ioncache-ai-tools/commit/2112c1c385cba62163a03e2be97e97df0efe1755))

## 1.15.4 (2026-11-28)

### New

* add autonomous development intake and argument hints ([#99](https://github.com/ioncache/ioncache-ai-tools/issues/99)) ([e695642](https://github.com/ioncache/ioncache-ai-tools/commit/e695642aca5e02c6439fbbb064008cdeccaf8bf6))

### Updated

* None.

### Fixed

* clarify and deduplicate question-check warnings ([#98](https://github.com/ioncache/ioncache-ai-tools/issues/98)) ([0bb45fe](https://github.com/ioncache/ioncache-ai-tools/commit/0bb45fe431855ca1b95a8451fc81a4099f92cd20))
* give the settings skill a plugin-specific name ([#96](https://github.com/ioncache/ioncache-ai-tools/issues/96)) ([4ccfc9c](https://github.com/ioncache/ioncache-ai-tools/commit/4ccfc9c2562f7d3ed9c34efcb9258e5688830ff9))
* preserve project opt-outs across paths and plugin versions ([#94](https://github.com/ioncache/ioncache-ai-tools/issues/94)) ([454b679](https://github.com/ioncache/ioncache-ai-tools/commit/454b679be3e63ea08d7495b2fd11ce33f3932f7c))
* preserve review history across coding CLIs ([#95](https://github.com/ioncache/ioncache-ai-tools/issues/95)) ([c7e16ca](https://github.com/ioncache/ioncache-ai-tools/commit/c7e16ca3545409042bbdf9f3446d4b8e22811689))

## 1.15.3 (2026-11-27)

### New

* add task-focused context handoffs ([#91](https://github.com/ioncache/ioncache-ai-tools/issues/91)) ([2f09f96](https://github.com/ioncache/ioncache-ai-tools/commit/2f09f9601e0cb1d2262bb3ea8ff040ce1d14f44c))

### Updated

* **docs:** updated README ([#89](https://github.com/ioncache/ioncache-ai-tools/issues/89)) ([3610ee5](https://github.com/ioncache/ioncache-ai-tools/commit/3610ee5ba66fe5b8d48a4c0c57d7951b9a3b4328))
* make plugin features and defaults discoverable ([#92](https://github.com/ioncache/ioncache-ai-tools/issues/92)) ([f203483](https://github.com/ioncache/ioncache-ai-tools/commit/f2034831a37cb1a14b243ea0d5eb99b359bedcca))
* release 1.15.2 ([2018ba1](https://github.com/ioncache/ioncache-ai-tools/commit/2018ba114b64c907dd9613dc544c725d32ccf9b4))
* remove generated Node compile cache ([54183dd](https://github.com/ioncache/ioncache-ai-tools/commit/54183dda963c5e4fba6326b0fcbdcc9dc8048504))

### Fixed

* preserve replies when response validation fails ([#93](https://github.com/ioncache/ioncache-ai-tools/issues/93)) ([3b9c9b3](https://github.com/ioncache/ioncache-ai-tools/commit/3b9c9b3f8844463efe2e42e03c6177d4e38c09f8))
* recover reviewer report formatting without repeating reviews ([#90](https://github.com/ioncache/ioncache-ai-tools/issues/90)) ([6973abf](https://github.com/ioncache/ioncache-ai-tools/commit/6973abfed590d83e09f8216a09443516c15e8040))

## 1.15.1 (2026-11-27)

### New

* add incremental delivery planning to autonomous development ([#69](https://github.com/ioncache/ioncache-ai-tools/issues/69)) ([ab8d580](https://github.com/ioncache/ioncache-ai-tools/commit/ab8d5801adbb94aca10179dd390125c50f19a071)), references [#183](https://github.com/ioncache/ioncache-ai-tools/issues/183)

### Updated

* None.

### Fixed

* None.

## 1.15.0 (2026-11-27)

### New

* None.

### Updated

* None.

### Fixed

* None.

## 1.14.3 (2026-11-27)

### New

* None.

### Updated

* None.

### Fixed

* keep settings pane controls visible and align states ([#88](https://github.com/ioncache/ioncache-ai-tools/issues/88)) ([73c7b3c](https://github.com/ioncache/ioncache-ai-tools/commit/73c7b3c883b7fa45ddcbc72d3adee245ac6760f8))

## 1.14.2 (2026-11-27)

### New

* improve plugin settings discoverability and pane clarity ([#86](https://github.com/ioncache/ioncache-ai-tools/issues/86)) ([c781f10](https://github.com/ioncache/ioncache-ai-tools/commit/c781f10803628000c61d9dc9aaf0ac2c9fa2d20a))

### Updated

* None.

### Fixed

* None.

## 1.14.1 (2026-11-26)

### New

* None.

### Updated

* None.

### Fixed

* correlate question turns across skill invocations on all hosts ([#87](https://github.com/ioncache/ioncache-ai-tools/issues/87)) ([14da323](https://github.com/ioncache/ioncache-ai-tools/commit/14da32364fe432987c93f6d2783ea9f36367cece))

## 1.14.0 (2026-11-26)

### New

* add grouped plugin settings controls ([#85](https://github.com/ioncache/ioncache-ai-tools/issues/85)) ([8756c92](https://github.com/ioncache/ioncache-ai-tools/commit/8756c929f333ad89bdd6f2da45e1b3107ec74f4c))

### Updated

* None.

### Fixed

* None.

## 1.13.9 (2026-11-25)

### New

* None.

### Updated

* None.

### Fixed

* enforce Claude and Codex user-question turns ([#78](https://github.com/ioncache/ioncache-ai-tools/issues/78)) ([52f884a](https://github.com/ioncache/ioncache-ai-tools/commit/52f884acd580a74cc7c7bf55edae00fbbb276d38))

## 1.13.8 (2026-11-25)

### New

* publish readable development audits per PR ([#76](https://github.com/ioncache/ioncache-ai-tools/issues/76)) ([cb3648c](https://github.com/ioncache/ioncache-ai-tools/commit/cb3648c27485e0451a97aec22de6150688036f23))

### Updated

* None.

### Fixed

* restore Copilot question guards without blocking workers ([#77](https://github.com/ioncache/ioncache-ai-tools/issues/77)) ([dbafc18](https://github.com/ioncache/ioncache-ai-tools/commit/dbafc18d411060cbda8b1d9e06cb8531eb634218))

## 1.13.7 (2026-11-24)

### New

* None.

### Updated

* None.

### Fixed

* publish archived audits independently of run state ([#75](https://github.com/ioncache/ioncache-ai-tools/issues/75)) ([df6312f](https://github.com/ioncache/ioncache-ai-tools/commit/df6312f2d577983f7dbea009bf0ea292f7770efd))

## 1.13.6 (2026-11-24)

### New

* None.

### Updated

* speed up python self-check suites ([#68](https://github.com/ioncache/ioncache-ai-tools/issues/68)) ([b868b2d](https://github.com/ioncache/ioncache-ai-tools/commit/b868b2ddf511fda6709b66c7846595bef5fd58f6))

### Fixed

* add writer standards and bounded development recovery ([#70](https://github.com/ioncache/ioncache-ai-tools/issues/70)) ([53330fe](https://github.com/ioncache/ioncache-ai-tools/commit/53330fead643491a9252f7840662b100972046f2))
* preserve unresolved findings and track follow-up issues ([#74](https://github.com/ioncache/ioncache-ai-tools/issues/74)) ([6a34d6d](https://github.com/ioncache/ioncache-ai-tools/commit/6a34d6dbb37ff17adfd331ab8bc29581ec793c10))

## 1.13.5 (2026-11-23)

### New

* None.

### Updated

* None.

### Fixed

* keep autonomous development batches launchable and recoverable ([#67](https://github.com/ioncache/ioncache-ai-tools/issues/67)) ([e3410f1](https://github.com/ioncache/ioncache-ai-tools/commit/e3410f1cfb801ddf42235c4520d1acb80e26d55a))
* let agents request live documentation fetches past the cache ([#66](https://github.com/ioncache/ioncache-ai-tools/issues/66)) ([b1fd106](https://github.com/ioncache/ioncache-ai-tools/commit/b1fd1063d77353e24d4165059d2b34c99c85a1e3))

## 1.13.4 (2026-11-23)

### New

* None.

### Updated

* None.

### Fixed

* unblock autonomous development preflight, launch and delivery ([#65](https://github.com/ioncache/ioncache-ai-tools/issues/65)) ([42b54e0](https://github.com/ioncache/ioncache-ai-tools/commit/42b54e0f1906c1e88b478422104906a3ce4032fc))

## 1.13.3 (2026-11-23)

### New

* None.

### Updated

* None.

### Fixed

* make autonomous development handoffs script-owned ([#63](https://github.com/ioncache/ioncache-ai-tools/issues/63)) ([afba7f8](https://github.com/ioncache/ioncache-ai-tools/commit/afba7f84b50322b8c82cf85967faa6d209f246d7))

## 1.13.2 (2026-11-20)

### New

* None.

### Updated

* None.

### Fixed

* **review:** clarify launch prerequisites and cancellation ([#62](https://github.com/ioncache/ioncache-ai-tools/issues/62)) ([385133e](https://github.com/ioncache/ioncache-ai-tools/commit/385133e5b1eff63a8ca495962a767d4737938009))

## 1.13.1 (2026-11-19)

### New

* None.

### Updated

* None.

### Fixed

* preserve autonomous development progress and review history ([#55](https://github.com/ioncache/ioncache-ai-tools/issues/55)) ([8744576](https://github.com/ioncache/ioncache-ai-tools/commit/874457608de252eead4d1e1eb1a5829ffe48b429))

## 1.13.0 (2026-11-18)

### New

* **review:** post findings to pull requests and restructure the report ([#57](https://github.com/ioncache/ioncache-ai-tools/issues/57)) ([45d36cd](https://github.com/ioncache/ioncache-ai-tools/commit/45d36cd3fb3992293a2a6688c8d0808d6998904b))

### Updated

* None.

### Fixed

* clarify PR review comment writing and verification ([#59](https://github.com/ioncache/ioncache-ai-tools/issues/59)) ([a25f97a](https://github.com/ioncache/ioncache-ai-tools/commit/a25f97aa7f786c3e8b68e4f709182d22c01032f1))
* **questions:** fail open for unverified prompt origins ([#60](https://github.com/ioncache/ioncache-ai-tools/issues/60)) ([9a11a08](https://github.com/ioncache/ioncache-ai-tools/commit/9a11a082286d88e49e20c563e4e51deee2e9661b))

## 1.12.1 (2026-11-16)

### New

* None.

### Updated

* None.

### Fixed

* **questions:** restore answer-only enforcement for question turns ([#56](https://github.com/ioncache/ioncache-ai-tools/issues/56)) ([cacf2d3](https://github.com/ioncache/ioncache-ai-tools/commit/cacf2d34bd9e010877f2b6d5a5d611ddb635924c))

## 1.12.0 (2026-11-16)

### New

* add autonomous development workflow ([#51](https://github.com/ioncache/ioncache-ai-tools/issues/51)) ([d17e468](https://github.com/ioncache/ioncache-ai-tools/commit/d17e4683e91091d3907608f09c8b05efbf9b7081))
* **review:** isolate categories and adapt checks to target stacks ([#54](https://github.com/ioncache/ioncache-ai-tools/issues/54)) ([0d07c36](https://github.com/ioncache/ioncache-ai-tools/commit/0d07c3660ccb78ea48b1033f9d5fc3e057b30b39))

### Updated

* None.

### Fixed

* None.

## 1.11.3 (2026-11-13)

### New

* None.

### Updated

* None.

### Fixed

* **review:** require single-purpose review workers ([#53](https://github.com/ioncache/ioncache-ai-tools/issues/53)) ([d91a69b](https://github.com/ioncache/ioncache-ai-tools/commit/d91a69b372efdb3f51a1522a8fd9dca209094b26))

## 1.11.2 (2026-11-13)

### New

* **review:** add model controls and refine finding criteria ([#52](https://github.com/ioncache/ioncache-ai-tools/issues/52)) ([64588f1](https://github.com/ioncache/ioncache-ai-tools/commit/64588f1b83fbf1db72422edb4b6f861620551f8b))

### Updated

* None.

### Fixed

* None.

## 1.11.1 (2026-11-13)

### New

* None.

### Updated

* **review:** streamline review setup and caller validation ([#50](https://github.com/ioncache/ioncache-ai-tools/issues/50)) ([dbf5bcc](https://github.com/ioncache/ioncache-ai-tools/commit/dbf5bccd3ee506331a84dbde999adebfb7e69c96))

### Fixed

* None.

## 1.11.0 (2026-11-13)

### New

* None.

### Updated

* None.

### Fixed

* replace stateful scope gates with autonomous guidance ([#49](https://github.com/ioncache/ioncache-ai-tools/issues/49)) ([b7ad6ce](https://github.com/ioncache/ioncache-ai-tools/commit/b7ad6ce7d1f7dafec89ee1d005379a40931959c9)), references [github/copilot-cli#5441](https://github.com/github/copilot-cli/issues/5441)

## 1.10.0 (2026-11-12)

### New

* None.

### Updated

* remove graphify integration ([#48](https://github.com/ioncache/ioncache-ai-tools/issues/48)) ([0984426](https://github.com/ioncache/ioncache-ai-tools/commit/09844261de403721fbfe6dd0ed2fab3c714185d5))

### Fixed

* None.

## 1.9.3 (2026-11-11)

### New

* **review:** prioritize actionable findings ([#47](https://github.com/ioncache/ioncache-ai-tools/issues/47)) ([9675dd0](https://github.com/ioncache/ioncache-ai-tools/commit/9675dd05c11720f79e03d5cb8574ff6614b8057c))

### Updated

* None.

### Fixed

* None.

## 1.9.2 (2026-11-11)

### New

* None.

### Updated

* remove automatic scope and answer reviews ([#46](https://github.com/ioncache/ioncache-ai-tools/issues/46)) ([1f9f193](https://github.com/ioncache/ioncache-ai-tools/commit/1f9f19398f05976b963cd9ea6b22cb090bf9aee8))
* restore skill discovery and direct invocation ([#43](https://github.com/ioncache/ioncache-ai-tools/issues/43)) ([61c548d](https://github.com/ioncache/ioncache-ai-tools/commit/61c548de2c899a18f7093ac0d47da0c577f7df42))
* streamline README and retire roadmap ([#42](https://github.com/ioncache/ioncache-ai-tools/issues/42)) ([4318b9e](https://github.com/ioncache/ioncache-ai-tools/commit/4318b9e67ca28173956286afdd1ef227d90d5d17))

### Fixed

* check Node before creating worktrees ([#44](https://github.com/ioncache/ioncache-ai-tools/issues/44)) ([fe6762a](https://github.com/ioncache/ioncache-ai-tools/commit/fe6762ab8a080656973809cc36b1b25efc8612c9))
* enforce the worktree Node version requirement ([#45](https://github.com/ioncache/ioncache-ai-tools/issues/45)) ([7a83a52](https://github.com/ioncache/ioncache-ai-tools/commit/7a83a52b99a39e3f807fe4e5002c94a488e4fd9b))

## 1.9.1 (2026-11-09)

### New

* **review:** improve coverage and report handoffs ([#39](https://github.com/ioncache/ioncache-ai-tools/issues/39)) ([55390c8](https://github.com/ioncache/ioncache-ai-tools/commit/55390c8d0523d20ceeaf1ba5418f41099c442ba9))

### Updated

* None.

### Fixed

* None.

## 1.9.0 (2026-11-09)

### New

* **config:** reconcile feature settings and retire claim checks ([#38](https://github.com/ioncache/ioncache-ai-tools/issues/38)) ([503437c](https://github.com/ioncache/ioncache-ai-tools/commit/503437c73d981cb3eeeb249c80e65f6c87b68723))

### Updated

* added repo level AGENTS.md ([c869070](https://github.com/ioncache/ioncache-ai-tools/commit/c8690704e72616599f6a4c9d6473b243b06eb76a))

### Fixed

* None.

## 1.8.1 (2026-11-07)

### New

* None.

### Updated

* backfilled changelog ([1f69b7d](https://github.com/ioncache/ioncache-ai-tools/commit/1f69b7d77f3c4c0a47aae71b57f64b5391428ce5))

### Fixed

* **hooks:** preserve approval context and denial evidence ([#37](https://github.com/ioncache/ioncache-ai-tools/issues/37)) ([71fed42](https://github.com/ioncache/ioncache-ai-tools/commit/71fed4249a675c3e4fd8364c7f8f76a162f8cb49))

## 1.8.0 (2026-11-07)

### New

* add shared documentation lookup cache ([#30](https://github.com/ioncache/ioncache-ai-tools/issues/30)) ([c5c2c89](https://github.com/ioncache/ioncache-ai-tools/commit/c5c2c89ff3652e05c7a63649b1ce9a7d77a10647))
* add shared review orchestration ([#32](https://github.com/ioncache/ioncache-ai-tools/issues/32)) ([937598f](https://github.com/ioncache/ioncache-ai-tools/commit/937598f4176ca211ec9a914753f0458c6d6f39ba))
* add system-level engineering judgment ([#35](https://github.com/ioncache/ioncache-ai-tools/issues/35)) ([cd3b6a7](https://github.com/ioncache/ioncache-ai-tools/commit/cd3b6a7c479b84ca82f347b4cd38d89a74ad0d64))
* add versioned changelog tooling ([#36](https://github.com/ioncache/ioncache-ai-tools/issues/36)) ([a44ddda](https://github.com/ioncache/ioncache-ai-tools/commit/a44ddda49d725d8edf7a83a4021d331d6a15124b))

### Updated

* **skills:** make PR comments brief and conversational ([#33](https://github.com/ioncache/ioncache-ai-tools/issues/33)) ([f3facf9](https://github.com/ioncache/ioncache-ai-tools/commit/f3facf9d34234cd640ae13d19aecfdbb71fd57a2))

### Fixed

* enable shared docs cache across all harnesses ([#31](https://github.com/ioncache/ioncache-ai-tools/issues/31)) ([4bf6877](https://github.com/ioncache/ioncache-ai-tools/commit/4bf68777ed4c4633e07a3453c4ec2863e2dbd3a0))
* **hooks:** reduce recurring context with bounded turn enforcement ([#34](https://github.com/ioncache/ioncache-ai-tools/issues/34)) ([3d9201a](https://github.com/ioncache/ioncache-ai-tools/commit/3d9201af467e40eb9c34585e7152d2e5a641ba44))

## 1.7.0 (2026-11-05)

### New

- Add reusable PR writing skill (#28) ([4154456](https://github.com/ioncache/ioncache-ai-tools/commit/415445678eeb664aa5b74dbb63f3658f445ede4b)).

### Updated

- None.

### Fixed

- Clarify and streamline PR review comments (#29) ([fc3f867](https://github.com/ioncache/ioncache-ai-tools/commit/fc3f867fa1e9b31b994dafd08bbb432c10ad437f)).

## 1.6.0 (2026-11-04)

### New

* add draft PR review comment skill ([#25](https://github.com/ioncache/ioncache-ai-tools/issues/25)) ([f2aaaf4](https://github.com/ioncache/ioncache-ai-tools/commit/f2aaaf4eddeaee9417de32ed3926a23142e4cfb7))
* add read-only review and triage loop ([#26](https://github.com/ioncache/ioncache-ai-tools/issues/26)) ([1265032](https://github.com/ioncache/ioncache-ai-tools/commit/1265032c6f845f028707b84891545c3ca3fd760b))

### Updated

* enforce conventional commit messages ([#27](https://github.com/ioncache/ioncache-ai-tools/issues/27)) ([503b0d6](https://github.com/ioncache/ioncache-ai-tools/commit/503b0d60aaab69c2de8a10228b358dd0e8bc245b))

### Fixed

* None.

## 1.5.1 (2026-10-28)

### New

* None.

### Updated

* None.

### Fixed

* focus dependency review reports on project breakage ([#24](https://github.com/ioncache/ioncache-ai-tools/issues/24)) ([d5469ac](https://github.com/ioncache/ioncache-ai-tools/commit/d5469ace4c74ca8826afcce3e286081fe4f03204))

## 1.5.0 (2026-10-28)

### New

* add dependency-aware Dependabot PR review skill ([#23](https://github.com/ioncache/ioncache-ai-tools/issues/23)) ([4ee9a87](https://github.com/ioncache/ioncache-ai-tools/commit/4ee9a87c5e4c1deb194af1d6f53cf59d82b54348))

### Updated

* release 1.5.0 and document dependency review skill ([f6cb71c](https://github.com/ioncache/ioncache-ai-tools/commit/f6cb71cb7027a8b0bd89ee24df2999934448390c))

### Fixed

* improve guardrails and workflow recovery ([#21](https://github.com/ioncache/ioncache-ai-tools/issues/21)) ([7187ec5](https://github.com/ioncache/ioncache-ai-tools/commit/7187ec5a58fb479cd329500be799f437be7f0039))

## 1.4.2 (2026-10-19)

### New

* None.

### Updated

* None.

### Fixed

* **hooks:** disable the claim-evidence guard ([#18](https://github.com/ioncache/ioncache-ai-tools/issues/18)) ([162440c](https://github.com/ioncache/ioncache-ai-tools/commit/162440c39a0c5622c88064c6f37fc8cc2556790e))
* permit evidence reviews during question turns ([64b0fef](https://github.com/ioncache/ioncache-ai-tools/commit/64b0fefbc96d9c25c504b2295cc46bcebc572835))

## 1.4.1 (2026-10-02)

### New

* add autonomous review and fix loops ([#15](https://github.com/ioncache/ioncache-ai-tools/issues/15)) ([be32d64](https://github.com/ioncache/ioncache-ai-tools/commit/be32d64ce0aad6ef9e4e84e441578953b08a0ef4))
* **hooks:** add complete-source claim evidence guard ([#16](https://github.com/ioncache/ioncache-ai-tools/issues/16)) ([8d0e762](https://github.com/ioncache/ioncache-ai-tools/commit/8d0e762a74e2578f8d4960276b9605f4db1133f8))
* upgrade codex functionality ([a1fce24](https://github.com/ioncache/ioncache-ai-tools/commit/a1fce243452211ba645314e5b4c4f64ff319a52a))

### Updated

* **dev:** updated repo level copilot instructions ([bef5ab4](https://github.com/ioncache/ioncache-ai-tools/commit/bef5ab48b5c744c6bba7f40ffc84af52e19c9228))
* **docs:** updated README ([f3f47e6](https://github.com/ioncache/ioncache-ai-tools/commit/f3f47e6938104dea419fb0f04ad83f75615b0b49))

### Fixed

* **hooks:** correct guard parsing and evidence boundaries ([#17](https://github.com/ioncache/ioncache-ai-tools/issues/17)) ([9745f66](https://github.com/ioncache/ioncache-ai-tools/commit/9745f6642058f973da9679ef51a4cc650a978d89))
* **hooks:** handle rule-discovery failures ([#14](https://github.com/ioncache/ioncache-ai-tools/issues/14)) ([438c214](https://github.com/ioncache/ioncache-ai-tools/commit/438c214080418b4613a2e004ba043663e77569e9))
* improve cross-harness hook reliability and workflow portability ([#13](https://github.com/ioncache/ioncache-ai-tools/issues/13)) ([64f2f48](https://github.com/ioncache/ioncache-ai-tools/commit/64f2f4884f46adedee2c65580d43df40e0a18e02))

## 1.4.0 (2026-09-29)

### New

* add GitHub Copilot CLI plugin support ([#12](https://github.com/ioncache/ioncache-ai-tools/issues/12)) ([4b0465f](https://github.com/ioncache/ioncache-ai-tools/commit/4b0465fb78670f797fbbcafcdb9e2e83682ba717))

### Updated

* **dev:** added initial copoilot instructions ([272f415](https://github.com/ioncache/ioncache-ai-tools/commit/272f4150ddc7f2f920075e296add0b47653d7b6c))

### Fixed

* None.

## 1.3.0 (2026-09-29)

### New

* **hooks:** remove git commit/push authorization guards ([#11](https://github.com/ioncache/ioncache-ai-tools/issues/11)) ([1790e05](https://github.com/ioncache/ioncache-ai-tools/commit/1790e05cca42f3c3e43dae3318ab7368accd0984))

### Updated

* None.

### Fixed

* None.

## 1.2.0 (2026-09-21)

### New

* added .graphifyignore to create worktree ([031fd2d](https://github.com/ioncache/ioncache-ai-tools/commit/031fd2dbab5f93efddc6f666dc06a3702167914f))
* **rules:** add never_push_without_asking ([#5](https://github.com/ioncache/ioncache-ai-tools/issues/5)) ([1d86aa4](https://github.com/ioncache/ioncache-ai-tools/commit/1d86aa49c3764916045b48e5e08d14d3378b94f2))

### Updated

* document plugin reinstall and removal ([80adbd1](https://github.com/ioncache/ioncache-ai-tools/commit/80adbd1357b4229d11e7c2ae0063241a65dab04e))
* undo push authorization hooks ([#5](https://github.com/ioncache/ioncache-ai-tools/issues/5)) ([3ba7965](https://github.com/ioncache/ioncache-ai-tools/commit/3ba79655d8b208da9ba4fcb8d0119c9820e646ac))
* undo push-hook false-positive fixes ([#7](https://github.com/ioncache/ioncache-ai-tools/issues/7)) ([ef4f608](https://github.com/ioncache/ioncache-ai-tools/commit/ef4f608d65685a39b228d1e6e7819b0056b1bd1b))
* updated README ([0f877e1](https://github.com/ioncache/ioncache-ai-tools/commit/0f877e1c37da20f6b5c8a1a618d2bea8fd89772c))
* updated README structure ([acbf74b](https://github.com/ioncache/ioncache-ai-tools/commit/acbf74b3f74d98443d2957870ac84cd0cc08a628))

### Fixed

* **hooks:** clarify that only mutating tools are blocked on a pending question ([#4](https://github.com/ioncache/ioncache-ai-tools/issues/4)) ([bb2c6d0](https://github.com/ioncache/ioncache-ai-tools/commit/bb2c6d02912f14b4cd2d98e7762e321461826644))
* **hooks:** rebuild the git authorization guard on the captured prompt ([#8](https://github.com/ioncache/ioncache-ai-tools/issues/8)) ([119fc14](https://github.com/ioncache/ioncache-ai-tools/commit/119fc14280e7b24cd54342a367b0d395b439f3b9))
* **hooks:** stop the git push hook denying unrelated commands ([#7](https://github.com/ioncache/ioncache-ai-tools/issues/7)) ([3b48fbc](https://github.com/ioncache/ioncache-ai-tools/commit/3b48fbce51c0e28c716b8081dcd12670ec0ca713))
* **hooks:** unpunctuated questions and pending-question bypasses ([#2](https://github.com/ioncache/ioncache-ai-tools/issues/2)) ([ca6eca5](https://github.com/ioncache/ioncache-ai-tools/commit/ca6eca5378c12466c0eb110658fecce34840299b))

## 1.1.0 (2026-09-14)

### New

* add documentation-writing skill, license, and CI validation ([6adfeed](https://github.com/ioncache/ioncache-ai-tools/commit/6adfeed6e4415167dbdff25addf9f85fad223fd2))
* added a docs first skill ([e98a079](https://github.com/ioncache/ioncache-ai-tools/commit/e98a079430f8972541bc6c8c9cb75379508fcc08))
* **codex:** add plugin support and shared skills and commands ([68bddfb](https://github.com/ioncache/ioncache-ai-tools/commit/68bddfb6e3fdec72ac4c1b4507045baf49cf8f0a))
* **hooks:** add generic rule engine ([#1](https://github.com/ioncache/ioncache-ai-tools/issues/1)) ([1e34afc](https://github.com/ioncache/ioncache-ai-tools/commit/1e34afce208047eb21ad2dae6b2329b3994855ac))

### Updated

* organize README reference tables ([87f5633](https://github.com/ioncache/ioncache-ai-tools/commit/87f563377596a5c4bf03fafdf5a22749ce929fa7))
* use repository owner in installation examples ([5f34e65](https://github.com/ioncache/ioncache-ai-tools/commit/5f34e65640a5fc03673d4fc3087f7e7e1c4e50e5))

### Fixed

* None.

## 1.0.0 (2026-07-29)

### New

* None.

### Updated

* initialize plugin scaffolding ([6de9f96](https://github.com/ioncache/ioncache-ai-tools/commit/6de9f96b7bd368afcea6290fcaeae14402e6a23d))

### Fixed

* None.
