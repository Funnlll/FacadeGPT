# FacadeGPT model training

The web application ships only trained model artifacts. Raw research datasets remain in the separate `zn-facade-ml` repository.

Run the scripts with the research environment:

```powershell
python training/train_orientation_models.py --source-root K:\FileK\AAAAASCD\zn-facade-ml
python training/build_pareto_data.py --source K:\FileK\AAAAASCD\zn-facade-ml\Python\nsga3_history.npz
python training/generate_west_demo_nsga.py
```

The first command joins each orientation by the ten design parameters, trains one energy model and one sDA model per orientation, and writes a validation manifest. The second command creates a lightweight static reference point cloud for the frontend.

The third command reproduces the classroom west-facing dataset with NSGA-III. It follows the settings in `s-moo-xgb-lcc更正.ipynb`, evaluates the production west-facing surrogate models, and writes the same JSON payload to the backend and frontend. The four selected classroom results are the LCCE minimum, LCC minimum, sDA maximum, and a normalized ideal-point compromise on the non-dominated front.
