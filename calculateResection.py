import os
import math
from pathlib import Path


#Measurement file read by the resection (Linux location)
measurementDirectory = Path.home() / "Desktop" / "Trimble Serial Communication" / "Measurements"
measurementFilePath = str(measurementDirectory / "S9 HP Measurements.txt")


#Slope distance correction settings (same as the Excel sheet)
passivePrismConstant = -25.0           #mm, SD' = SD + PC
activePrismConstant = 10.0             #mm, SD' = SD + PC
temperature = 25.0                     #degrees C

#Curvature & refraction correction settings (same as the Excel sheet)
useCurvature = 1                       #1 = on, 0 = off
useRefraction = 1                      #1 = on, 0 = off
refractionCoefficient = 0.13           #k, coefficient of terrestrial refraction
earthRadius = 6378137.0                #m, WGS-84 semi-major axis
#Carrier wavelength, refractive index and pressure come from correctionValues (main.py)


#Read every entry in S9 HP Measurements.txt into a list of dictionaries
def read_measurement_file(correctionValues):
    measurements = []

    with open(measurementFilePath, "r", encoding = "utf-8") as measurementFile:
        for line in measurementFile:
            fields = line.strip().split(",")

            #Skip header and incomplete lines
            if len(fields) < 5 or not fields[0].strip().isdigit():
                continue

            #Use the value saved with the measurement; older rows without it use the current correctionValues
            def optional(position, default):
                if len(fields) > position and fields[position].strip() not in ("", "N.A"):
                    return float(fields[position])
                return default

            try:
                measurements.append({
                    "index": int(fields[0]),
                    "timestamp": fields[1].strip(),
                    "date": fields[1].strip().split(" ")[0],
                    "horizontalAngle": float(fields[2]),
                    "verticalAngle": float(fields[3]),
                    "slopeDistance": float(fields[4]) * 1000.0,     #metres to mm
                    "targetType": fields[9].strip() if len(fields) > 9 else "Passive Prism",
                    "carrierWavelength": optional(11, correctionValues["carrierWavelength"]),
                    "refractiveIndex": optional(12, correctionValues["refractiveIndex"]),
                    "pressure": optional(13, correctionValues["atmosphericPressure"])
                })
            except ValueError:
                continue

    return measurements


#Ask user to pick one date from the dates found in the file
def select_date(measurements):
    dates = sorted(set(measurement["date"] for measurement in measurements))

    print("\n--- Available Dates ---")
    for number, date in enumerate(dates, start = 1):
        count = sum(1 for measurement in measurements if measurement["date"] == date)
        print(f"{number}: {date} ({count} measurements)")

    while True:
        choice = input("Select date: ").strip()

        if choice.isdigit() and 1 <= int(choice) <= len(dates):
            return dates[int(choice) - 1]

        print("Invalid choice.")


#Show measurements of the selected date and ask user to pick 3 indexes
def select_three_measurements(measurements, selectedDate):
    dayMeasurements = [measurement for measurement in measurements if measurement["date"] == selectedDate]

    print(f"\n--- Measurements on {selectedDate} ---")
    print(f"{'Index':>6}  {'Time':<12}  {'HA (deg)':>19}  {'VA (deg)':>19}  {'SD (mm)':>19}  {'Target':<14}")
    for measurement in dayMeasurements:
        print(f"{measurement['index']:>6}  "
              f"{measurement['timestamp'].split(' ')[1]:<12}  "
              f"{measurement['horizontalAngle']:>19.13f}  "
              f"{measurement['verticalAngle']:>19.13f}  "
              f"{measurement['slopeDistance']:>19.10f}  "
              f"{measurement['targetType']:<14}")

    byIndex = {measurement["index"]: measurement for measurement in dayMeasurements}
    prompts = ("Index of OP (origin prism, 0,0,0): ",
               "Index of XP (+X axis prism): ",
               "Index of P3 (third prism): ")
    selected = []

    for prompt in prompts:
        while True:
            choice = input(prompt).strip()

            if not choice.isdigit() or int(choice) not in byIndex:
                print("Index not found on this date.")
                continue

            if int(choice) in [measurement["index"] for measurement in selected]:
                print("Index already selected.")
                continue

            selected.append(byIndex[int(choice)])
            break

    return selected


#Prism constant from the target type saved with the measurement
def prism_constant(prism):
    targetType = prism["targetType"].lower()

    if "active" in targetType:
        return activePrismConstant
    if "passive" in targetType:
        return passivePrismConstant

    print(f"Warning: measurement #{prism['index']} has target type '{prism['targetType']}'. "
          f"Using passive prism constant {passivePrismConstant:.1f} mm.")
    return passivePrismConstant


#Step 1: Slope distance correction (prism constant, then PPM)
def correct_slope_distance(prism):
    if None in (prism["refractiveIndex"], prism["carrierWavelength"], prism["pressure"]):
        raise ValueError(f"Measurement #{prism['index']} has no carrier wavelength, refractive index or pressure. Connect to the total station first.")

    ppm = prism["refractiveIndex"] - prism["carrierWavelength"] * prism["pressure"] / (273.16 + temperature)
    prismConstant = prism_constant(prism)

    slopeDistancePC = prism["slopeDistance"] + prismConstant
    slopeDistanceCorrected = slopeDistancePC + slopeDistancePC * ppm * 1e-6

    return slopeDistanceCorrected, ppm, prismConstant, slopeDistancePC


#Step 1b: Curvature & refraction correction of the vertical angle
#VA3 = VA2 - [(Curv - k * Refr) * SD1 / (2 * R)] * 180 / pi, SD1 = SD after prism constant (in metres, same unit as R)
def correct_vertical_angle(verticalAngle, slopeDistancePC):
    slopeDistanceMetres = slopeDistancePC / 1000.0
    correction = ((useCurvature - refractionCoefficient * useRefraction) * slopeDistanceMetres
                  / (2 * earthRadius)) * 180.0 / math.pi

    return verticalAngle - correction, correction


#Step 2: Split slope distance into horizontal and vertical distance
#theta = VA - 90 (+360 if negative), VD positive when prism is below the total station
def split_slope_distance(slopeDistance, verticalAngle):
    theta = (verticalAngle - 90.0) % 360.0

    verticalDistance = slopeDistance * math.sin(math.radians(theta))
    horizontalDistance = slopeDistance * math.cos(math.radians(theta))

    return horizontalDistance, verticalDistance, theta


#Step 3: HA quadrant (0-90 = 1st, 90-180 = 4th, 180-270 = 3rd, 270-360 = 2nd)
def ha_quadrant(horizontalAngle):
    horizontalAngle = horizontalAngle % 360.0

    if horizontalAngle < 90.0:
        return 1
    if horizontalAngle < 180.0:
        return 4
    if horizontalAngle < 270.0:
        return 3
    return 2


#Alpha: angle from the nearest 0 or 180 degree line
def ha_alpha(horizontalAngle):
    horizontalAngle = horizontalAngle % 360.0
    quadrant = ha_quadrant(horizontalAngle)

    if quadrant == 1:
        return horizontalAngle
    if quadrant == 2:
        return 360.0 - horizontalAngle
    if quadrant == 3:
        return horizontalAngle - 180.0
    return 180.0 - horizontalAngle


#Step 4: Angle A at the total station between two prisms (quadrant formulas)
#Same quadrant: |a - b|
#1&2, 3&4: a + b
#1&3, 2&4: 180 - |a - b|
#1&4, 2&3: 180 - a - b
def angle_at_total_station(haFirst, haSecond):
    quadrantFirst, quadrantSecond = ha_quadrant(haFirst), ha_quadrant(haSecond)
    alpha, beta = ha_alpha(haFirst), ha_alpha(haSecond)
    pair = (min(quadrantFirst, quadrantSecond), max(quadrantFirst, quadrantSecond))

    if quadrantFirst == quadrantSecond:
        angle = abs(alpha - beta)
    elif pair in ((1, 2), (3, 4)):
        angle = alpha + beta
    elif pair in ((1, 3), (2, 4)):
        angle = 180.0 - abs(alpha - beta)
    else:
        angle = 180.0 - alpha - beta

    #Check against |HA1 - HA2| (360 minus it if over 180)
    check = abs(haFirst - haSecond) % 360.0
    if check > 180.0:
        check = 360.0 - check

    return angle, check, (quadrantFirst, quadrantSecond), (alpha, beta)


#Cosine rule: side opposite the angle
def cosine_rule_side(sideB, sideC, angleDegrees):
    return math.sqrt(sideB ** 2 + sideC ** 2
                     - 2 * sideB * sideC * math.cos(math.radians(angleDegrees)))


#Calculate prism and total station coordinates (same steps as the slides and Excel sheet)
def calculate_resection(prismOP, prismXP, prismP3):
    prisms = (prismOP, prismXP, prismP3)

    #Step 1: Slope distance correction
    corrected = [correct_slope_distance(prism) for prism in prisms]
    sdOP, sdXP, sdP3 = (value[0] for value in corrected)
    ppms = tuple(value[1] for value in corrected)
    prismConstants = tuple(value[2] for value in corrected)

    #Step 1b: Curvature & refraction correction of VA (uses SD after prism constant)
    vaCorrected = [correct_vertical_angle(prism["verticalAngle"], value[3]) for prism, value in zip(prisms, corrected)]
    vaOP, vaXP, vaP3 = (value[0] for value in vaCorrected)
    vaCorrections = tuple(value[1] for value in vaCorrected)

    #Step 2: Split slope distance into HD and VD (corrected VA3)
    hdOP, vdOP, thetaOP = split_slope_distance(sdOP, vaOP)
    hdXP, vdXP, thetaXP = split_slope_distance(sdXP, vaXP)
    hdP3, vdP3, thetaP3 = split_slope_distance(sdP3, vaP3)

    #Step 3 and 4: Angle A at total station, then cosine rule distances
    angleOPXP = angle_at_total_station(prismOP["horizontalAngle"], prismXP["horizontalAngle"])
    angleOPP3 = angle_at_total_station(prismOP["horizontalAngle"], prismP3["horizontalAngle"])
    angleXPP3 = angle_at_total_station(prismXP["horizontalAngle"], prismP3["horizontalAngle"])

    distanceOPXP = cosine_rule_side(hdOP, hdXP, angleOPXP[0])
    distanceOPP3 = cosine_rule_side(hdOP, hdP3, angleOPP3[0])
    distanceXPP3 = cosine_rule_side(hdXP, hdP3, angleXPP3[0])

    #Step 5: XP lies on the +X axis
    xpX, xpY = distanceOPXP, 0.0

    #Step 6: P3 by circle subtraction
    #  OP to P3: P3x^2 + P3y^2 = OPP3^2
    #  XP to P3: (P3x - XPx)^2 + P3y^2 = XPP3^2
    #  Subtract: P3x^2 - (P3x - XPx)^2 = OPP3^2 - XPP3^2  ->  P3x
    p3X = (distanceOPP3 ** 2 - distanceXPP3 ** 2 + xpX ** 2) / (2 * xpX)
    p3YMagnitude = math.sqrt(max(distanceOPP3 ** 2 - p3X ** 2, 0.0))

    if p3YMagnitude < 1e-6:
        raise ValueError("P3 lies on the OP-XP line. Choose a different third prism.")

    #Step 7: Sign of P3y by cross product in the total station frame
    #x = HD * cos(HA) (ahead), y = -HD * sin(HA) (left)
    def local_point(hd, ha):
        return (hd * math.cos(math.radians(ha)), -hd * math.sin(math.radians(ha)))

    pointOP = local_point(hdOP, prismOP["horizontalAngle"])
    pointXP = local_point(hdXP, prismXP["horizontalAngle"])
    pointP3 = local_point(hdP3, prismP3["horizontalAngle"])

    vectorA = (pointXP[0] - pointOP[0], pointXP[1] - pointOP[1])     #OP -> XP
    vectorB = (pointP3[0] - pointOP[0], pointP3[1] - pointOP[1])     #OP -> P3
    cross = vectorA[0] * vectorB[1] - vectorA[1] * vectorB[0]

    #Cross > 0: left turn, P3 left of OP->XP (Y positive). Cross < 0: right turn (Y negative)
    p3Y = p3YMagnitude if cross > 0 else -p3YMagnitude

    #Step 8: Heights (OP = 0, Z = VD_OP - VD_prism)
    xpZ = vdOP - vdXP
    p3Z = vdOP - vdP3

    #Step 9: Total station X by circle subtraction of OP and XP (both have Y = 0)
    tsX = (hdOP ** 2 - hdXP ** 2 + xpX ** 2) / (2 * xpX)

    #Total station Y by circle subtraction of XP and P3 (linear equation)
    coefX = 2 * (p3X - xpX)
    coefY = 2 * (p3Y - xpY)
    constant = (hdXP ** 2 - hdP3 ** 2) - (xpX ** 2 + xpY ** 2) + (p3X ** 2 + p3Y ** 2)
    tsY = (constant - coefX * tsX) / coefY
    tsZ = vdOP

    #Checks: prism distances from final coordinates, and TS distance to each prism vs HD
    distanceCheck = (math.hypot(xpX, xpY),
                     math.hypot(p3X, p3Y),
                     math.hypot(p3X - xpX, p3Y - xpY))
    residuals = (hdOP - math.hypot(tsX, tsY),
                 hdXP - math.hypot(tsX - xpX, tsY - xpY),
                 hdP3 - math.hypot(tsX - p3X, tsY - p3Y))

    return {
        "ppm": ppms,
        "prismConstant": prismConstants,
        "correctedSlopeDistance": (sdOP, sdXP, sdP3),
        "correctedVerticalAngle": (vaOP, vaXP, vaP3),
        "verticalAngleCorrection": vaCorrections,
        "theta": (thetaOP, thetaXP, thetaP3),
        "horizontalDistance": (hdOP, hdXP, hdP3),
        "verticalDistance": (vdOP, vdXP, vdP3),
        "angleAtTS": (angleOPXP, angleOPP3, angleXPP3),
        "distances": (distanceOPXP, distanceOPP3, distanceXPP3),
        "p3YMagnitude": p3YMagnitude,
        "pointsTS": (pointOP, pointXP, pointP3),
        "vectors": (vectorA, vectorB),
        "cross": cross,
        "linearEquation": (coefX, coefY, constant),
        "prismOP": (0.0, 0.0, 0.0),
        "prismXP": (xpX, xpY, xpZ),
        "prismP3": (p3X, p3Y, p3Z),
        "totalStation": (tsX, tsY, tsZ),
        "distanceCheck": distanceCheck,
        "residuals": residuals
    }


#Print all results to console
def print_resection(result, prismOP, prismXP, prismP3):
    names = ("OP", "XP", "P3")
    prisms = (prismOP, prismXP, prismP3)
    distanceOPXP, distanceOPP3, distanceXPP3 = result["distances"]
    xpX = result["prismXP"][0]
    p3X, p3Y, _ = result["prismP3"]
    vectorA, vectorB = result["vectors"]
    coefX, coefY, constant = result["linearEquation"]
    tsX, tsY, tsZ = result["totalStation"]

    print("\n--- 1. Slope Distance Correction ---")
    print(f"Passive PC = {passivePrismConstant:.1f} mm, Active PC = {activePrismConstant:.1f} mm, T = {temperature:.1f} C")
    for name, prism, sd, pc, ppm in zip(names, prisms, result["correctedSlopeDistance"], result["prismConstant"], result["ppm"]):
        print(f"{name} (#{prism['index']}, {prism['targetType']}): PC = {pc:.1f} mm, P = {prism['pressure']:.1f} hPa, "
              f"PPM = {ppm:.10f}, SD = {prism['slopeDistance']:.3f} mm -> SD'' = {sd:.6f} mm")

    print("\n--- 1b. Curvature & Refraction Correction ---")
    print(f"Curv = {useCurvature}, Refr = {useRefraction}, k = {refractionCoefficient}, R = {earthRadius:.0f} m")
    for name, prism, va3, correction in zip(names, prisms, result["correctedVerticalAngle"], result["verticalAngleCorrection"]):
        print(f"{name}: VA2 = {prism['verticalAngle']:.10f} deg, correction = {correction:.10f} deg "
              f"({correction * 3600:.4f}\"), VA3 = {va3:.10f} deg")

    print("\n--- 2. Split Slope Distance (theta = VA3 - 90) ---")
    for name, theta, hd, vd in zip(names, result["theta"], result["horizontalDistance"], result["verticalDistance"]):
        print(f"{name}: theta = {theta:.5f} deg, HD = {hd:.3f} mm, VD = {vd:.3f} mm")

    print("\n--- 3. Angle A at Total Station and Cosine Rule ---")
    for label, (angle, check, quadrants, alphas), distance in zip(("OP-XP", "OP-P3", "XP-P3"), result["angleAtTS"], result["distances"]):
        print(f"{label}: quadrants {quadrants[0]} & {quadrants[1]}, alpha = {alphas[0]:.5f}, beta = {alphas[1]:.5f}, "
              f"A = {angle:.5f} deg (check {check:.5f}), distance = {distance:.3f} mm")

    print("\n--- 4. P3 Coordinates (Circle Subtraction) ---")
    print(f"P3x^2 + P3y^2 = {distanceOPP3:.3f}^2")
    print(f"(P3x - {xpX:.3f})^2 + P3y^2 = {distanceXPP3:.3f}^2")
    print(f"P3x = {p3X:.3f}")
    print(f"P3y = +/-{result['p3YMagnitude']:.3f}")

    print("\n--- 5. P3y Sign (Cross Product) ---")
    for name, point in zip(names, result["pointsTS"]):
        print(f"{name} relative to TS = ({point[0]:.3f}, {point[1]:.3f})")
    print(f"a = OP -> XP = ({vectorA[0]:.3f}, {vectorA[1]:.3f})")
    print(f"b = OP -> P3 = ({vectorB[0]:.3f}, {vectorB[1]:.3f})")
    print(f"a x b = {result['cross']:,.1f} -> {'RIGHT turn, P3y negative' if result['cross'] < 0 else 'LEFT turn, P3y positive'}")
    print(f"P3y = {p3Y:.3f}")

    print("\n--- 6. Total Station Coordinates (Circle Subtraction) ---")
    print(f"Using OP and XP: TSx = {tsX:.3f}")
    print(f"Using XP and P3: {coefX:.3f} TSx + {coefY:.3f} TSy = {constant:.3f}")
    print(f"                 TSy = {tsY:.3f}")
    print(f"Height: TSz = 0 + VD_OP = {tsZ:.3f}")

    print("\n--- Coordinates (mm) ---")
    print("Origin = OP, +X = OP to XP, +Y = left, +Z = up")
    print(f"{'Point':<16}{'X':>12}{'Y':>12}{'Z':>12}{'HA':>12}{'VA':>11}{'SD':>11}{'HD':>11}{'VD':>10}")
    for label, prism, coordinates, sd, hd, vd in zip(names, prisms,
                                                      (result["prismOP"], result["prismXP"], result["prismP3"]),
                                                      result["correctedSlopeDistance"],
                                                      result["horizontalDistance"],
                                                      result["verticalDistance"]):
        print(f"{label:<16}{coordinates[0]:>12.3f}{coordinates[1]:>12.3f}{coordinates[2]:>12.3f}"
              f"{prism['horizontalAngle']:>12.5f}{prism['verticalAngle']:>11.5f}{sd:>11.3f}{hd:>11.3f}{vd:>10.3f}")
    print(f"{'Total Station':<16}{tsX:>12.3f}{tsY:>12.3f}{tsZ:>12.3f}")

    print("\n--- Check: Prism Distances from Final Coordinates ---")
    for label, measured, check in zip(("OP-XP", "OP-P3", "XP-P3"), result["distances"], result["distanceCheck"]):
        print(f"{label}: cosine rule = {measured:.3f} mm, from coordinates = {check:.3f} mm")

    print("\n--- Check: Measured HD minus Calculated Distance from Total Station ---")
    for name, residual in zip(names, result["residuals"]):
        print(f"{name}: {residual:.3f} mm")
    print()


#Main function called from main.py case 400
def calculate_total_station_coordinates(correctionValues):
    #1. Check that file exists
    if not os.path.isfile(measurementFilePath):
        print(f"Measurement file not found: {measurementFilePath}\n")
        return False

    measurements = read_measurement_file(correctionValues)

    if len(measurements) < 3:
        print("At least 3 measurements are required.\n")
        return False

    #2. Select date
    selectedDate = select_date(measurements)

    if sum(1 for measurement in measurements if measurement["date"] == selectedDate) < 3:
        print("At least 3 measurements are required on the selected date.\n")
        return False

    #3 and 4. Show measurements and select OP, XP, P3
    prismOP, prismXP, prismP3 = select_three_measurements(measurements, selectedDate)

    #5 to 7. Calculate
    result = calculate_resection(prismOP, prismXP, prismP3)

    #8. Print
    print_resection(result, prismOP, prismXP, prismP3)

    return True