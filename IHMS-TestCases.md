# Infrequent's Hotel Management System

## 1. Check-In and Reservations

| ID | Test Scenario | Precondition | Test Steps | Expected Result | Actual Result | Status |
|---|---|---|---|---|---|---|
| HTL_001 | Walk-in check-in | Room 101 is Available | 1. Click "Check-In / Reserve". 2. Enter name "Juan Dela Cruz" and phone "09123456789". 3. Select Room 101 and 3 hours. 4. Click "Confirm Booking" | Booking is saved, Room 101 becomes Occupied, and the receipt opens | Check-in confirmed. Booking appears in Current Bookings as Active, Room 101 shows Occupied, and the receipt dialog is displayed | Pass |
| HTL_002 | Create a future reservation | Room 102 is Available | 1. Change booking type to "Reservation (Future)". 2. Fill in guest details. 3. Select Room 102 and set a future date and time. 4. Click "Confirm Booking" | Reservation is saved as Reserved, listed in Reservations, and the receipt opens | "Reservation saved." appeared. The booking is listed under Reservations with a Reserved badge | Pass |
| HTL_003 | Check in a reservation | A Reserved booking exists and the room is free | 1. Open Reservations. 2. Click "Check In" | Reservation becomes Active and the room becomes Occupied | The booking moved to Current Bookings as Active | Pass |
| HTL_NEG_001 | Check-in with blank name | User is on the Check-In page | 1. Leave name blank. 2. Enter a valid phone and select a room. 3. Click "Confirm Booking" | Error: "Enter the guest's full name." | Booking was not saved. The message appeared above the buttons | Pass |
| HTL_NEG_002 | Check-in with invalid phone | User is on the Check-In page | 1. Enter a valid name. 2. Enter phone "abc123". 3. Click "Confirm Booking" | Error: "Enter a valid phone number." | Booking was not saved. The message appeared | Pass |
| HTL_NEG_003 | Deposit larger than total | User is on the Check-In page | 1. Enter a valid name and phone. 2. Select Room 101 and 3 hours (PHP 300). 3. Enter deposit 500. 4. Click "Confirm Booking" | Error: "Deposit cannot exceed the total bill." | Booking was not saved. The message appeared | Pass |
| HTL_NEG_004 | Overlapping reservation | Room 102 is reserved on a future date from 2:00 PM for 3 hours | 1. Choose Reservation type and enter valid guest details. 2. Reserve Room 102 on the same date at 3:00 PM (15:00). 3. Click "Confirm Booking" | Error: "Time conflict with [name] (...)" | Reservation was not saved. The conflict message appeared | Pass |
| HTL_028 | Show the number of days box | User is on the Check-In page | 1. Open "Duration". 2. Select "Multiple days (custom)" | "Number of days" box appears with a default value of 2 | "Number of days" box appeared with 2 filled in | Pass |
| HTL_029 | Summary for a 2-day stay | Room 101 is Available | 1. Select Room 101. 2. Select "Multiple days (custom)". 3. Enter 2 days | Duration shows "2 days (48 hours)", rate and total are PHP 2,200.00, check-out is 48 hours after check-in | Summary showed "2 days (48 hours)", PHP 2,200.00 and a check-out 48 hours after check-in | Pass |
| HTL_030 | Walk-in check-in for 3 days | Room 201 is Available with no reservation in the next 3 days | 1. Enter valid guest details. 2. Select Room 201 and 3 days. 3. Click "Confirm Booking" | Booking is saved for 72 hours with a total of PHP 5,400.00, Room 201 becomes Occupied, receipt opens. Current Bookings shows "3d" | "Check-in confirmed." Booking saved for 72 hours at PHP 5,400.00, Room 201 became Occupied, receipt opened, duration shows "3d" | Pass |
| HTL_031 | Multiple-day reservation | Room 301 has no booking on the chosen dates | 1. Choose Reservation type and enter valid guest details. 2. Select Room 301, a future date, and 2 days. 3. Click "Confirm Booking" | Reservation is saved for 48 hours with a total of PHP 6,000.00 | "Reservation saved." Reserved for 48 hours at PHP 6,000.00 | Pass |
| HTL_NEG_015 | Invalid number of days | User is on the Check-In page | 1. Enter valid guest details and select a room. 2. Select "Multiple days (custom)". 3. Enter "0" (repeat with "abc" and "366"). 4. Click "Confirm Booking" | Error: "Enter the number of days (1 to 365)." | "Enter the number of days (1 to 365)." appeared for 0, abc and 366. No booking was saved | Pass |
| HTL_NEG_016 | Multiple-day stay overlaps a reservation | Room 102 is Available and has a reservation starting tomorrow | 1. Enter valid guest details. 2. Select Room 102 and 3 days for a walk-in. 3. Click "Confirm Booking" | Error: "Time conflict with [name] (...)" | Time conflict message appeared and the walk-in was not saved | Pass |

## 2. Current Bookings

| ID | Test Scenario | Precondition | Test Steps | Expected Result | Actual Result | Status |
|---|---|---|---|---|---|---|
| HTL_004 | Search existing booking | Active bookings exist | 1. Click "Current Bookings". 2. Enter a name, phone, or room number in the search box | Only matching bookings are displayed | Matching bookings were displayed and the count updated | Pass |
| HTL_NEG_005 | Search non-existent booking | Active bookings exist | 1. Click "Current Bookings". 2. Enter "zzzz" in the search box | No results | "No current bookings" empty state was displayed | Pass |
| HTL_005 | Edit and transfer room | Booking in Room 101, Room 103 is Available | 1. Click "Edit". 2. Change the name and select Room 103. 3. Click "Save Changes" | Details are updated, Room 101 becomes Available, Room 103 becomes Occupied | "Booking updated." appeared. The booking shows Room 103 | Pass |
| HTL_006 | Extend an active stay | Active Regular booking exists | 1. Click "Extend". 2. Keep "+3 hours". 3. Click "Apply Extension" | Duration increases by 3 hours and PHP 300 is added to the total | "Stay extended." appeared. Check-out time and total were updated | Pass |
| HTL_NEG_006 | Extension overlaps a reservation | A reservation starts right after the current stay | 1. Click "Extend". 2. Select +6 hours. 3. Click "Apply Extension" | Error: "Cannot extend: overlaps with [name] (...)" | The extension was blocked and the message appeared | Pass |

## 3. Check-Out, Cancel and Receipts

| ID | Test Scenario | Precondition | Test Steps | Expected Result | Actual Result | Status |
|---|---|---|---|---|---|---|
| HTL_007 | Check out with overtime | Regular guest is 40 minutes past check-out | 1. Click "Check Out". 2. Review the suggested overtime. 3. Click "Confirm Check Out" | Overtime of PHP 100 is suggested, booking becomes Checked Out, room becomes Available, receipt opens | Overtime field showed 100. The booking moved to History and the receipt was displayed | Pass |
| HTL_008 | Cancel a booking | Active booking exists | 1. Click "Cancel". 2. Enter reason "Guest cancelled". 3. Click "Confirm Cancel" | Booking is Cancelled, room becomes Available, not counted in revenue | "Booking cancelled and room freed." appeared. The booking is in History as Cancelled | Pass |
| HTL_009 | Save receipt as file | Receipt dialog is open | 1. Click "Save as File" | A .txt file is created in the receipts folder | "Receipt saved to ..." appeared and receipts/INF-xxxxx.txt was created | Pass |
| HTL_NEG_007 | Invalid amount at check-out | Check-out dialog is open | 1. Enter "abc" in Overtime fee. 2. Click "Confirm Check Out" | Error: "Enter a valid amount for Overtime fee." | Check-out was not completed and the message appeared | Pass |

## 4. Rooms, Calendar, Dashboard and History

| ID | Test Scenario | Precondition | Test Steps | Expected Result | Actual Result | Status |
|---|---|---|---|---|---|---|
| HTL_010 | Filter rooms | Rooms exist | 1. Click "Rooms". 2. Select type "VIP" and status "Available" | Only available VIP rooms are displayed | Only matching rooms were displayed and the count updated | Pass |
| HTL_NEG_008 | Filter with no matching rooms | All VIP rooms are Occupied | 1. Click "Rooms". 2. Select VIP and Available | No results | "No rooms match" empty state was displayed | Pass |
| HTL_011 | Inspect a date on the calendar | Bookings exist | 1. Click "Calendar". 2. Click a date | Side panel lists each room's booking or "Available all day" | Panel updated with the date's rooms and counts | Pass |
| HTL_012 | Dashboard statistics | Bookings exist | 1. Click "Dashboard" | Available, Occupied, Active/Reserved counts and "Booked Today" (total of non-cancelled bookings with check-in today) are shown | Cards displayed correct counts. Cancelled bookings are not counted in the amount | Pass |
| HTL_013 | Filter history | History has checked-out and cancelled bookings | 1. Click "History". 2. Select "Cancelled Only" | Only cancelled bookings are displayed | Only cancelled bookings were displayed | Pass |

## 5. Additional Scenarios

| ID | Test Scenario | Precondition | Test Steps | Expected Result | Actual Result | Status |
|---|---|---|---|---|---|---|
| HTL_014 | Walk-in lists only available rooms | Room 101 is Occupied | 1. Open Check-In / Reserve. 2. Open the Room dropdown with Walk-In selected | Occupied rooms are not listed | Room 101 is missing; only Available rooms are shown | Pass |
| HTL_015 | Summary updates live | User is on the Check-In page and Room 201 is Available | 1. Select Room 201 (VIP) and 10 hours. 2. Enter extra charges 100 and discount 50 | Rate PHP 900.00, total PHP 950.00 | Summary shows rate PHP 900.00 and total PHP 950.00 | Pass |
| HTL_016 | Partial payment shows balance | User is on the Check-In page and Room 102 is Available | 1. Select Room 102 and 3 hours (PHP 300). 2. Enter deposit 100 | Paid PHP 100.00, Balance PHP 200.00 | Summary shows "Paid: PHP 100.00 \| Balance: PHP 200.00" | Pass |
| HTL_017 | No overtime within grace period | Guest is 10 minutes past check-out | 1. Click "Check Out" | Overtime fee is PHP 0 | Overtime field showed 0 | Pass |
| HTL_018 | View receipt | A booking exists | 1. Click "Receipt" on a booking | Receipt shows receipt no. (INF-00001 format), guest, room, times, charges, payment, and total | Guest Receipt dialog displayed the correct details | Pass |
| HTL_019 | Quick check-in from a room tile | Room 103 is Available | 1. Click "Rooms". 2. Click "Check In" on Room 103 | Check-In page opens with Room 103 preselected | Check-In page opened with Room 103 selected | Pass |
| HTL_020 | Reserve from the calendar | A date with an available room is selected | 1. Click "Calendar". 2. Click a date. 3. Click "Reserve" on an available room | Check-In page opens in Reservation mode with the room and date filled in | Form opened with Reservation type, the room, and the date prefilled | Pass |
| HTL_NEG_009 | Reserve for now while room is occupied | Room 101 is Occupied | 1. Choose Reservation type and enter valid guest details. 2. Select Room 101 with the current date and time. 3. Click "Confirm Booking" | Error: "Cannot reserve for right now while the room is occupied. Pick a future time." | Reservation was not saved. The message appeared | Pass |
| HTL_NEG_010 | Check in a reservation while room is occupied | Room 101 has an Active guest and a Reserved booking | 1. Open Reservations. 2. Click "Check In" | Warning: "Room 101 is still occupied by [name]. Check them out first." | A "Cannot Check In" warning appeared and the reservation stayed Reserved | Pass |

## 6. Edit, Check-Out and Calendar Scenarios

| ID | Test Scenario | Precondition | Test Steps | Expected Result | Actual Result | Status |
|---|---|---|---|---|---|---|
| HTL_021 | Add extra charges and discount in Edit | Active booking of PHP 300 exists | 1. Click "Edit". 2. Enter extra charges 100 and discount 50. 3. Click "Save Changes" | Total becomes PHP 350.00 | Booking total updated to PHP 350.00 | Pass |
| HTL_022 | Check-out total recalculates | Check-out dialog is open | 1. Enter overtime 100, extra charges 50, discount 30 | Final total = base + 100 + 50 - 30 | FINAL TOTAL and balance updated live | Pass |
| HTL_023 | Extension preview and auto price | Extend dialog is open for a Regular room | 1. Change "Extend by" to +10 hours | Charge becomes 550 and the new check-out time is shown | Charge showed 550 and "New check-out: ..." updated | Pass |
| HTL_024 | Navigate calendar months | Calendar page is open | 1. Click ">". 2. Click "<". 3. Click "Today" | Month changes and "Today" returns to the current month | Month label and grid updated correctly | Pass |
| HTL_025 | Filter calendar by room | Calendar page is open | 1. Select "Room 101" in the room filter | Only Room 101 bookings are displayed | Calendar and side panel showed only Room 101 | Pass |
| HTL_026 | Upcoming check-outs on dashboard | Active bookings exist | 1. Open Dashboard | Up to 6 active bookings sorted by check-out time with time left and status | List displayed in check-out order with badges | Pass |
| HTL_027 | Status badge reflects time left | An Active booking ends in 20 minutes | 1. Open Current Bookings. 2. After the check-out time passes, open Current Bookings again | Badge shows "Ending Soon", then "Overdue" after the page is reopened | Badge displayed "Ending Soon", then "Overdue" past check-out | Pass |
| HTL_NEG_011 | Edit with blank name | Edit dialog is open | 1. Clear the name. 2. Click "Save Changes" | Error: "Enter guest's full name." | Booking was not updated. The message appeared | Pass |
| HTL_NEG_012 | Edit with invalid phone | Edit dialog is open | 1. Enter phone "12". 2. Click "Save Changes" | Error: "Enter a valid phone number." | Booking was not updated. The message appeared | Pass |
| HTL_NEG_013 | Edit deposit exceeds total | Edit dialog is open for a PHP 300 booking | 1. Enter deposit 1000. 2. Click "Save Changes" | Error: "Deposit cannot exceed the total bill." | Save was blocked and the message appeared | Pass |
| HTL_NEG_014 | Negative discount | User is on the Check-In page | 1. Enter a valid name and phone and select a room. 2. Enter discount "-50". 3. Click "Confirm Booking" | Error: "Discount cannot be negative." | Booking was not saved. The message appeared | Pass |
