# Deviations from the pre-registration (6 Dec 2026)

`docs/preregistration.md` is left unchanged. These are the changes made after it, and why.

1. **Deployed model is v3, without age band and group.** While wiring the server's tag reply to the station
   ESP32, we confirmed that our ticket desk asks for neither a child's age band nor whether they came with a group,
   and we decided not to add those questions. v1 and v2 need age band, so they cannot run on the real system.
   v3 keeps every other v2 input (station, minutes since last tap, visit order, the child's earlier answers today,
   after 16:30, weekend). C was chosen on S2 only, as before. The choice to drop the two inputs came from the
   kiosk, not from test results.
2. **B1 changed.** The pre-registered B1 (age band x station table) also needs age band. The live shadow baseline B1
   is now a station x time-slot table (weekday before 12:00 / weekday from 12:00 / weekend), fitted on S1 only with the
   same shrinkage. The old table is still scored offline as B1a, for reference. **B0, the primary comparison, is unchanged.**
3. **S3 and S4 were re-run with v3 in the loop.** The simulator runs the deployed model live (its hint decisions change
   what later simulated children answer), so S3 and S4 were generated again with the same seeds, plans and planted
   faults. S1 and S2 are byte-identical to the earlier run. S3 now has 1,180 answers from 300 children (was 1,146 / 287)
   and S4 1,094 / 270 (was 1,050 / 258), because the hint decisions feed back into the random draws.
4. **Decision rule unchanged in form.** The S2 threshold check and the S1+S2 fix choice were re-run with v3 and chose
   the same values: gap <= -0.10, n >= 30; after the S3 failure, z = 2.33 with 5 answers in a row.
